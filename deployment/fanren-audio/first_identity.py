"""Bound, non-consuming writer identity check. No input, ledger or model access."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import sys


def verify(spec, actor, run, now, reserve=0):
    if not (actor["task"] == run and actor["agent"] == spec["writer"]
            and all(actor[k] == spec[k+"_id"] for k in ("workspace", "project", "issue"))):
        raise ValueError("wrong execution identity")
    start, end = (datetime.fromisoformat(spec[k].replace("Z", "+00:00"))
                  for k in ("valid_from", "valid_until"))
    if (start.utcoffset() != timedelta(0) or end.utcoffset() != timedelta(0)
            or not start <= now <= now + timedelta(seconds=reserve) < end):
        raise ValueError("approval outside period")


def diagnose(spec, actor, run, now):
    verify(spec, actor, run, now)
    probes = {"foreign_issue": (dict(actor, issue=None), now),
              "foreign_agent": (dict(actor, agent=None), now),
              "expired": (actor, datetime.fromisoformat(spec["valid_until"].replace("Z", "+00:00")))}
    for key, (candidate, when) in probes.items():
        try:
            verify(spec, candidate, run, when)
        except ValueError:
            continue
        raise ValueError("identity check failed: " + key)
    return dict(identity="matched", task=run, agent=actor["agent"], issue=actor["issue"],
                simulated_rejections=list(probes), execution_permitted=False)


def probe(expected):
    root = Path(__file__).resolve().parent
    manifest = (root/"probe.json").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != expected:
        raise ValueError("probe pin")
    spec = json.loads(manifest)
    for name in ("first_identity.py", "run_scope.py", "guard_writer.py", "cert.pem", "endpoint.json"):
        path = root/name
        if (path.resolve(strict=True) != path or path.stat().st_nlink != 1
                or hashlib.sha256(path.read_bytes()).hexdigest() != spec["files"][name]):
            raise ValueError("probe drift")
    sys.path.insert(0, str(root))
    import run_scope
    import guard_writer
    ctx = run_scope.identity(Path.cwd(), os.environ)
    local = dict(task=ctx["id"], agent=ctx["agent_id"], issue=ctx["issue_id"],
                 workspace=ctx["workspace_id"], project=spec["project_id"])
    verify(spec, local, ctx["id"], datetime.now(timezone.utc))
    ctx["temp"] = run_scope.scratch(ctx["cwd"])
    data = run_scope.capture(ctx["temp"], [sys.executable, "-IBS", str(root/"run_scope.py"), "_probe"])
    run_scope.require(data == run_scope.PAYLOAD, "spill mismatch")
    runs = run_scope.native(ctx, "issue", "runs", ctx["issue_id"], "--active")
    run_scope.check_run(ctx, runs)
    issue = run_scope.native(ctx, "issue", "get", ctx["issue_id"])
    run_scope.require(issue["project_id"] == spec["project_id"] and issue["id"] == ctx["issue_id"]
                      and not issue.get("archived_at"), "issue mismatch")
    actor, _, bindings = guard_writer.resolve("recording.claim")
    result = diagnose(spec, actor, ctx["id"], datetime.now(timezone.utc))
    result.update(bindings=len(bindings), temp_verified=True, directory=ctx["cwd"].name)
    return result


if __name__ == "__main__":
    if sys.platform != "win32" or not (sys.flags.isolated and sys.dont_write_bytecode and sys.flags.no_site):
        raise SystemExit("isolated Windows Python -IBS required")
    print(json.dumps(probe(sys.argv[1])))
