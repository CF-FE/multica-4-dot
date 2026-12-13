"""Run one trusted adapter per original registration. No polling or new credentials."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

# Explicit, reviewed host binding. Business input never selects a module.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from production_cycle.fanren import SCENES, local_result, route


def main(root, release, mode, args):
    if mode in ("after", "inspect-result"):
        registration, = args
        policy = json.loads((root / "pilot.json").read_bytes())
        with sqlite3.connect((root / "source.sqlite3").as_uri()+"?mode=ro", uri=True) as db:
            if mode == "inspect-result":
                db.execute("BEGIN")
                print(json.dumps(local_result(db, registration, policy), ensure_ascii=False))
                return
            mode = route(db, registration, policy)
        if mode is None:
            return
        args = ["after", registration]
    if mode not in ("audio", "cover"):
        raise ValueError("unsupported adapter")
    sys.argv = [mode+"-cycle", *args]
    sys.path[:0] = [str(release / ("fanren-"+mode)), str(root / "cycle")]
    if mode == "audio":
        if args[:1] == ["role-check"]:
            from role_adapter import main as inspect_roles
            _, issue = args
            return inspect_roles(root, issue)
        if args[:1] == ["repair-preview"]:
            sys.argv = ["repair-preview", *args[1:]]
            import pause_preview
            pause_preview.main()
            return
        from warm import overlay_env
        os.environ.update(overlay_env(os.environ))
        if args and args[0] in ("assembly-check", "assembly-plan", "adopt-preview", "adopt-role", "sign-role"):
            from role_adopt import main as selection
            return selection(root, release, *args)
        if args[:1] == ["record-role"]:
            from role_record import record
            return record(root, release, *args[1:])
        os.environ["FANREN_CYCLE_INNER"] = "1"
        import audio_cycle
        audio_cycle.main(root)
    else:
        import cover_cycle
        result = cover_cycle.cli(root)
        if result is not None:
            print(cover_cycle.canonical(result))


if __name__ == "__main__":
    os.umask(0o077)
    release = Path(__file__).resolve().parents[1]
    try:
        main(release.parents[1], release, sys.argv[1], sys.argv[2:])
    except (ValueError, KeyError, IndexError, TypeError, sqlite3.Error,
            OSError, subprocess.SubprocessError) as exc:
        message = str(exc)[:220] if isinstance(exc, ValueError) else type(exc).__name__
        sys.exit("production-cycle: " + message)
