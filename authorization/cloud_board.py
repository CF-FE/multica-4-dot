"""Tencent native session view. Check native read scope before every projected query."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import http.client
import re
from functools import partial
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from protocol import RULES, require

VIEWER = "e4bbeb4b-52ec-44bd-94c1-0795c376ed05"
PORT = 18741
ORIGIN = f"10.207.56.3:{PORT}"
FIELDS = set(
    "event_id scope workspace_id project_id issue_id at level action purpose kind execution_id status reason remaining".split()
)


SOURCE_FIELDS = {"authority", "source_revision", "logical_id", "source_id", "sync_at"}


def session(headers):
    values = [part.strip().partition("=")[2] for line in headers.get_all("Cookie", [])
              for part in line.split(";") if part.strip().startswith("multica_auth=")]
    if (headers.get_all("Authorization") or len(values) != 1 or
            not re.fullmatch(r"[A-Za-z0-9-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", values[0])):
        raise PermissionError()
    return "multica_auth=" + values[0]


def native(cookie, ws, resource, verb, key):
    if resource == "user":
        path = "/api/me"
    elif resource in ("project", "issue"):
        path = f"/api/{resource}s/{key}"
    else:
        raise PermissionError()
    conn = http.client.HTTPConnection("backend", 8080, timeout=5)
    try:
        conn.request("GET", path, headers={"Cookie": cookie, "X-Workspace-ID": ws})
        response = conn.getresponse()
        if response.status in (401, 403, 404):
            raise PermissionError()
        if response.status != 200:
            raise RuntimeError("native unavailable")
        body = response.read(2000001)
        require(len(body) <= 2000000, "oversized")
        return json.loads(body)
    finally:
        conn.close()


def project(scopes):
    result = subprocess.run(
        ["psql", "-XqAtw", "-v", "ON_ERROR_STOP=1", "-v", "viewer="+VIEWER,
         "-v", "scopes="+",".join(sorted(scopes))],
        input=(ROOT / "board.sql").read_bytes(),
        timeout=8, capture_output=True, check=True,
    )
    return [json.loads(s) for s in result.stdout.splitlines()]


def events(rules=RULES, *, read, fetch=project):
    allowed = {}
    for key, cfg in rules.items():
        ws = cfg["workspace"]
        try:
            if read(ws, "user", "profile", "get")["id"] != VIEWER:
                raise PermissionError("viewer changed")
            pr = read(ws, "project", "get", cfg["project"])
            item = read(ws, "issue", "get", cfg["issue"])
        except PermissionError:
            continue
        if (
            pr["workspace_id"],
            pr["id"],
            pr["visibility"],
            pr["archived_at"],
            item["workspace_id"],
            item["project_id"],
            item["id"],
        ) != (ws, cfg["project"], "workspace", None, ws, cfg["project"], cfg["issue"]):
            continue
        allowed[key] = (pr["title"], item["identifier"], item["title"])
    if not allowed:
        raise PermissionError("no visible scopes")
    rows = fetch(allowed)
    if not rows:
        raise PermissionError("no visible baseline")
    output = []
    for row in rows[:500]:
        scope = row["scope"]
        if scope not in allowed:
            raise PermissionError("projection scope mismatch")
        cfg = rules[scope]
        require(
            FIELDS <= set(row) <= FIELDS | SOURCE_FIELDS
            and all(type(row.get(k)) in (str, int, type(None)) for k in SOURCE_FIELDS)
            and row.get("authority", "UNKNOWN") in ("UNKNOWN", "multica", "guard_signed")
            and (row["workspace_id"], row["project_id"], row["issue_id"])
            == (cfg["workspace"], cfg["project"], cfg["issue"]),
            "projection mismatch",
        )
        row = dict(row)
        for field in SOURCE_FIELDS:
            if row.get(field) is None:
                row[field] = "UNKNOWN"
        name, key, title = allowed[scope]
        output.append(
            dict(
                row,
                project_name=name,
                issue_key=key,
                issue_title=title,
                issue_url="http://10.207.56.3:3000/cloud-work/issues/" + cfg["issue"],
                source="Authorization Guard",
            )
        )
    return dict(
        as_of=datetime.now(timezone.utc).isoformat(),
        source="Multica · 腾讯自部署 · 已登记范围",
        truncated=len(rows) > 500,
        events=output,
    )


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=b"{}", mime="application/json"):
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        try:
            if self.headers.get_all("Host") != [ORIGIN]:
                return self.reply(403)
            if self.path == "/":
                return self.reply(200, (ROOT / "board/index.html").read_bytes(), "text/html")
            if self.path != "/api/events":
                return self.reply(404)
            if (
                self.headers.get_all("X-Guard-View") != ["1"]
                or self.headers.get("Sec-Fetch-Site", "same-origin") != "same-origin"
                or self.headers.get("Origin", "http://" + ORIGIN) != "http://" + ORIGIN
            ):
                return self.reply(403)
            self.reply(200, json.dumps(events(read=partial(native, session(self.headers))), ensure_ascii=False).encode())
        except PermissionError:
            self.reply(403)
        except Exception as exc:
            print(type(exc).__name__, file=sys.stderr, flush=True)
            self.reply(503)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
