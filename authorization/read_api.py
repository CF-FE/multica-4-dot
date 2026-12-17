"""Private projection for the existing Multica connector. Never accept a task token."""
from pathlib import Path
import subprocess
from http.client import HTTPException

import native
import protocol as p

SQL = Path(__file__).with_name("board.sql").read_bytes()
p.require(SQL.count(b"COMMIT;") == SQL.count(b"BEGIN READ ONLY;") == 1, "projection contract")
SQL = SQL.replace(b"BEGIN READ ONLY;", b"BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;").replace(
    b"COMMIT;", b"SELECT release_guard.read_flags(:'scopes', :'viewer'::uuid) || "
    b"jsonb_build_object('delegation',release_guard.delegation_read(:'scopes', :'viewer'::uuid)); COMMIT;"
)



FIELDS = set("event_id scope workspace_id project_id issue_id at level action purpose kind execution_id status reason remaining".split())
SOURCE_FIELDS = {"authority", "source_revision", "logical_id", "source_id", "sync_at"}


def failure_status(exc):
    if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)):
        return 504
    if isinstance(exc, (ConnectionError, HTTPException, subprocess.CalledProcessError)):
        return 503
    if isinstance(exc, (ValueError, KeyError, TypeError, IndexError, AttributeError)):
        return 502
    return 500


def read(token, body_bytes):
    body = p.decode(body_bytes)
    if (not token or token.startswith("mat_") or not isinstance(body,dict)
            or set(body) != {"viewer","scopes"} or not isinstance(body["scopes"],list)
            or len(body["scopes"]) != 1 or not isinstance(body["scopes"][0],str)):
        return None
    viewer = body["viewer"]
    cfg = p.RULES.get(body["scopes"][0])
    if not cfg or not p.uuid(viewer):
        return None
    grants = p.decode(Path(__file__).with_name("readers.json").read_bytes())
    matches = [g for g in grants if (g["scope"],g["workspace_id"],g["project_id"],g["issue_id"]) ==
               (cfg["id"],cfg["workspace"],cfg["project"],cfg["issue"])]
    if len(matches)!=1 or not isinstance(matches[0]["connector"],list) or viewer not in matches[0]["connector"]:
        return None
    me = native.get(token, cfg, "/api/me", 1000000, diagnostic=True)
    if not me or p.decode(me).get("id") != viewer or not native.allowed(token, cfg, diagnostic=True):
        return None
    result = subprocess.run(
        ["psql", "-XqAtw", "-v", "ON_ERROR_STOP=1", "-v", "viewer=" + viewer, "-v", "channel=connector",
         "-v", "scopes=" + cfg["id"]], input=SQL, capture_output=True, timeout=7, check=True,
    )
    events = [p.decode(line) for line in result.stdout.splitlines()]
    flags = events.pop() if events else None
    if not events or not flags:
        return None
    for row in events:
        p.require(FIELDS <= set(row) <= FIELDS | SOURCE_FIELDS and
                  all(type(row.get(k)) in (str, int, type(None)) for k in SOURCE_FIELDS)
                  and row.get("authority", "UNKNOWN") in ("UNKNOWN", "multica", "guard_signed"), "source mismatch")
        p.require((row["workspace_id"], row["project_id"], row["issue_id"], row["scope"],
                   row["action"], row["level"], row["purpose"]) ==
                  (cfg["workspace"], cfg["project"], cfg["issue"], cfg["id"],
                   cfg["action"], "L" + str(cfg["level"]), cfg["purpose"]), "binding mismatch")
    flags["purpose_unverified"] = cfg.get("purpose_unverified", False)
    return {"flags": flags, "events": events, "binding": {key: cfg[key] for key in (
        "agent", "decision_id", "independent", "valid_from", "valid_until", "max_uses", "candidate"
    )}, "sources": list(cfg["anchors"])}
