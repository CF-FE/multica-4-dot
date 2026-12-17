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
from policy import ACTIONS

def readers():
    return json.loads((ROOT / "readers.json").read_bytes())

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


def project(scopes, viewer):
    # Reuse the same native membership / ACL projection without the event LIMIT.
    sql = (ROOT / "board.sql").read_bytes()
    cte, separator, _ = sql.partition(b"), events AS (")
    require(separator and sql.count(b"COMMIT;") == 1, "projection contract")
    catalog = cte[cte.index(b"WITH scopes AS"):]+b""")
SELECT json_build_object('visible',coalesce(json_agg(json_build_array(
 scope,workspace,project,issue_id,action,level,release_guard.delegation_status(scope,:'viewer'::uuid))), '[]'::json)) FROM scopes;
COMMIT;"""
    sql = sql.replace(b"BEGIN READ ONLY;", b"BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;")
    result = subprocess.run(
        ["psql", "-XqAtw", "-v", "ON_ERROR_STOP=1", "-v", "viewer="+viewer, "-v", "channel=board",
         "-v", "scopes="+",".join(sorted(scopes))],
        input=sql.replace(b"COMMIT;", catalog),
        timeout=8, capture_output=True, check=True,
    )
    rows = [json.loads(s) for s in result.stdout.splitlines()]
    return rows, rows.pop()["visible"]


def coverage(grants, rules, entries):
    output = []
    fields = {"resource","host","entry","state","version","verified_at","evidence","gap",
              "workspace_policy","project_policy","policy_version"}
    for entry in entries:
        scope = entry["scope"]
        if scope not in grants:
            continue
        cfg = rules[scope]
        require((entry["workspace_id"],entry["project_id"],entry["issue_id"]) ==
                (cfg["workspace"],cfg["project"],cfg["issue"]), "inventory mismatch")
        # Scope controls visibility only. It cannot lend a decision to a different operation.
        action = entry["action"]
        bound = action == cfg["action"]
        require(bound or (action in ACTIONS and ACTIONS[action].level >= 2), "unknown protected action")
        level = cfg["level"] if bound else ACTIONS[action].level
        require(all(v is None or isinstance(v,str) for k,v in entry.items() if k in fields),
                "invalid inventory")
        name, key, title, _ = grants[scope]
        item = {k:entry.get(k) for k in fields}
        require(item["state"] in ("verified","partial","missing","unknown"), "invalid coverage")
        if item["state"] == "verified":
            require(all(item[k] for k in ("resource","host","entry","version","verified_at","evidence"))
                    and not item["gap"], "missing deployment evidence")
            verified = datetime.fromisoformat(item["verified_at"].replace("Z","+00:00"))
            require(verified.tzinfo and verified <= datetime.now(timezone.utc), "invalid time")
        output.append(dict(item,scope=scope,workspace_id=cfg["workspace"],project_id=cfg["project"],
                           issue_id=cfg["issue"],project_name=name,issue_key=key,issue_title=title,
                           action=action,level="L"+str(level),purpose=cfg["purpose"] if bound else None,
                           permission="UNKNOWN" if bound else "no_matching_grant"))
    return output


def events(rules=RULES, *, read, fetch=project):
    grants = readers()
    viewer = None
    allowed = {}
    for key, cfg in rules.items():
        ws = cfg["workspace"]
        matches = [g for g in grants if (g["scope"],g["workspace_id"],g["project_id"],g["issue_id"]) ==
                   (key,ws,cfg["project"],cfg["issue"])]
        if len(matches) != 1 or not matches[0]["board"]:
            continue
        grant = matches[0]
        require(re.fullmatch("[A-Za-z0-9_-]+",grant["workspace_slug"]), "workspace slug")
        try:
            actual = read(ws, "user", "profile", "get")["id"]
            if not isinstance(grant["board"], list) or actual not in grant["board"]:
                continue
            if viewer is None:
                viewer = actual
            if viewer != actual:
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
        allowed[key] = (pr["title"], item["identifier"], item["title"], grant["workspace_slug"])
    if not allowed:
        raise PermissionError("no visible scopes")
    rows, visible = fetch(allowed,viewer)
    grants = {}
    delegations = []
    public = set("scope parent_id principal delegate approver status revision expires_at use_limit scope_kind until_revoked unmetered executor reason_code reserved consumed remaining evidence execution_id impact request_id decision_id".split())
    for scope, ws, project_id, issue, action, level, children in visible:
        if scope not in allowed:
            raise PermissionError("scope mismatch")
        cfg = rules[scope]
        require((ws,project_id,issue,action,level) ==
                (cfg["workspace"],cfg["project"],cfg["issue"],cfg["action"],str(cfg["level"])),
                "binding mismatch")
        grants[scope] = allowed[scope]
        name, key, title, _ = grants[scope]
        require(isinstance(children, list), "delegation list")
        for child in children:
            require(set(child) <= public and child["scope"] == scope
                    and all(type(v) in (str,int,type(None),bool) for v in child.values()), "delegation scope")
            delegations.append(dict(child, workspace_id=ws, project_id=project_id, issue_id=issue,
                                    project_name=name, issue_key=key, issue_title=title, action=action, level="L"+level))
    if not grants:
        raise PermissionError("no visible scopes")
    try:
        inventory = coverage(grants, rules, json.loads((ROOT / "coverage.json").read_bytes()))
    except (OSError, ValueError, KeyError, TypeError):
        inventory = None
    output = []
    for row in rows[:500]:
        scope = row["scope"]
        if scope not in grants:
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
        name, key, title, slug = allowed[scope]
        output.append(
            dict(
                row,
                project_name=name,
                valid_from=cfg.get("valid_from"), valid_until=cfg.get("valid_until"),
                max_uses=cfg.get("max_uses"),
                issue_key=key,
                issue_title=title,
                issue_url="http://10.207.56.3:3000/" + slug + "/issues/" + cfg["issue"],
                source="Authorization Guard",
            )
        )
    return dict(
        as_of=datetime.now(timezone.utc).isoformat(),
        source="Multica · 腾讯自部署 · 已登记范围",
        truncated=len(rows) > 500,
        events=output, coverage=inventory, delegations=delegations,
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
