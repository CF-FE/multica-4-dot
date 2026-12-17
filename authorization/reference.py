"""Private Decision Service projection. No caller-selected action or SQL path."""
import hmac
from pathlib import Path
import subprocess
import protocol as p

def snapshot(key, body):
    if not key.isascii() or len(key) != 64 or not hmac.compare_digest(
        Path("/run/guard/reference.key").read_text().strip(), key
    ):
        return None
    if not isinstance(body,dict) or set(body) != {"scope","decision_id"}:
        return None
    scope, anchor = body["scope"],body["decision_id"]
    cfg = p.RULES.get(scope)
    if (not cfg or not p.uuid(anchor) or cfg.get("mirror_source") != anchor
            or cfg["anchors"].get(anchor,[None])[0] != "member"):
        return None
    sql = "BEGIN READ ONLY; SELECT release_guard.reference(:'scope',:'anchor'::uuid); COMMIT;"
    raw = subprocess.run(
        ["psql", "-XqAtw", "-v", "ON_ERROR_STOP=1", "-v", "scope="+scope, "-v", "anchor="+anchor],
        input=sql.encode(), capture_output=True, timeout=6, check=True,
    ).stdout.strip()
    if not raw:
        return None
    data = p.decode(raw)
    for field in ("workspace", "project", "issue", "agent", "purpose", "action", "candidate", "max_uses"):
        p.require(data[field if field in ("purpose","action","candidate","max_uses") else field+"_id"] == cfg[field], "scope")
    return dict(data, schema=1, source="multica", **body)
