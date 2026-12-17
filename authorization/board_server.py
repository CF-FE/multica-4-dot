"""Single-user mac-work view. Check native read scope before every projected query."""
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from protocol import RULES, require

VIEWER = "e4bbeb4b-52ec-44bd-94c1-0795c376ed05"
PORT = 18741
ORIGIN = f"127.0.0.1:{PORT}"
FIELDS = set(
    "event_id scope workspace_id project_id issue_id at level action purpose kind execution_id status reason remaining".split()
)


def native(ws, *parts):
    result = subprocess.run(
        ["/usr/local/bin/multica", "--workspace-id", ws, *parts, "--output", "json"],
        capture_output=True,
        timeout=9,
    )
    if result.returncode:
        if any(
            part in result.stderr.lower()
            for part in (b"403", b"401", b"404", b"forbidden", b"not found")
        ):
            raise PermissionError("no access")
        raise RuntimeError("native unavailable")
    return json.loads(result.stdout)


def project(scopes):
    # Scope names originate solely in the installed, validated policy registry.
    command = (
        "sudo -n docker exec -i multica-postgres-1 psql -U multica -d multica -XqAtw -v ON_ERROR_STOP=1 -v viewer="
        + VIEWER
        + " -v scopes="
        + ",".join(sorted(scopes))
    )
    result = subprocess.run(
        [
            "/usr/bin/ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=5",
            "tencent",
            command,
        ],
        input=(ROOT / "board.sql").read_bytes(),
        timeout=12,
        capture_output=True,
        check=True,
    )
    return [json.loads(s) for s in result.stdout.splitlines()]


def events(rules=RULES, read=native, fetch=project):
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
            set(row) == FIELDS
            and (row["workspace_id"], row["project_id"], row["issue_id"])
            == (cfg["workspace"], cfg["project"], cfg["issue"]),
            "projection mismatch",
        )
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


def same_user(port):
    result = subprocess.run(
        [
            "/usr/sbin/lsof",
            "-nP",
            "-a",
            "-u",
            str(os.getuid()),
            "-iTCP:" + str(port),
            "-sTCP:ESTABLISHED",
            "-Fn",
        ],
        capture_output=True,
        timeout=4,
    )
    return f"n127.0.0.1:{port}->{ORIGIN}" in result.stdout.decode().splitlines()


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
            if self.headers.get_all("Host") != [ORIGIN] or not same_user(self.client_address[1]):
                return self.reply(403)
            if self.path == "/":
                return self.reply(200, (ROOT / "board/index.html").read_bytes(), "text/html")
            if self.path != "/api/events":
                return self.reply(404)
            if (
                self.headers.get("Sec-Fetch-Site") != "same-origin"
                or self.headers.get("Origin", "http://" + ORIGIN) != "http://" + ORIGIN
            ):
                return self.reply(403)
            self.reply(200, json.dumps(events(), ensure_ascii=False).encode())
        except PermissionError:
            self.reply(403)
        except Exception as exc:
            print(type(exc).__name__, file=sys.stderr, flush=True)
            self.reply(503)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
