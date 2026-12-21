"""Win native, assigned-agent, zero-consumption probe of one pinned register only."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import sys


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def package(root, pin):
    check(root.resolve(strict=True) == root, "package location")
    files = {}
    for path in root.iterdir():
        check(path.resolve(strict=True) == path and path.is_file() and not path.is_symlink()
              and path.stat().st_nlink == 1, "package path")
        files[path.name] = sha256(path.read_bytes()).hexdigest()
    raw = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    check(sha256(raw).hexdigest() == pin, "package pin")


def probe(root, pin):
    package(root, pin)
    sys.path.insert(0, str(root))
    import run_scope
    import voice_catalog as catalog
    from first_release import baseline
    spec = baseline()
    check(spec["enabled"] is False, "not a readback package")
    spec.update(spec["roles_binding"])
    ctx = run_scope.identity(Path.cwd(), os.environ)
    check(ctx["workspace_id"] == spec["workspace_id"] and ctx["agent_id"] == spec["writer"]
          and ctx["issue_id"] == spec["issue_id"], "wrong native context")
    ctx["temp"] = run_scope.scratch(ctx["cwd"])
    child = run_scope.capture(ctx["temp"], [sys.executable, "-IBS", str(root/"run_scope.py"), "_probe"])
    check(child == run_scope.PAYLOAD, "child isolation")

    def read(*args):
        return run_scope.native(ctx, *args)

    def assigned():
        runs = read("issue", "runs", spec["issue_id"], "--active")
        run_scope.check_run(ctx, runs)
        check(len(runs) == 1 and runs[0]["runtime_id"] == spec["writer_runtime"], "busy or wrong runtime")
        card = catalog.current(spec, read)
        check(card["assignee_type"] == "agent" and card["assignee_id"] == spec["writer"]
              and card["status"] in ("backlog", "in_progress"), "assignment changed")

    assigned()
    reg = spec["voice_register"]
    rows = read("issue", "comment", "list", spec["issue_id"], "--thread", reg["comment"], "--tail", "0", "--full")
    assigned()
    doc = catalog.resolve(spec, rows, datetime.now(timezone.utc))
    return dict(agent=ctx["agent_id"], task=ctx["id"], register=reg, revision=rows[0]["revision"],
                roles=len(doc["entries"]), turns=sum(len(v["turns"]) for v in doc["entries"].values()),
                pilots=len(doc["pilot_turns"]), sources=len(doc["sources"]), isolated=True,
                execution_permitted=False)


if __name__ == "__main__":
    check(sys.platform == "win32" and sys.flags.isolated and sys.flags.dont_write_bytecode
          and sys.flags.no_site and len(sys.argv) == 2, "Windows -IBS and one package digest required")
    print(json.dumps(probe(Path(__file__).absolute().parent, sys.argv[1]), separators=(",", ":")))
