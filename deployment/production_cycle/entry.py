"""Run one trusted adapter per original registration. No polling or new credentials."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import UUID

SCENES = {"audio.targeted-rework": "audio", "cover.internal_review": "cover"}


def route(db, registration, policy):
    row = db.execute("SELECT snapshot FROM fanren_outcome_units WHERE id=?",
                     (str(UUID(registration)),)).fetchone()
    if not row:
        return None
    snapshot = json.loads(row[0])
    if (snapshot.get("workspace_id") != policy["workspace_id"]
            or snapshot.get("project_id") != policy["project_id"]
            or snapshot.get("sample_kind") != "natural"):
        return None
    return SCENES.get(snapshot.get("scene"))


def main(root, release, mode, args):
    if mode == "after":
        registration, = args
        policy = json.loads((root / "pilot.json").read_bytes())
        with sqlite3.connect((root / "source.sqlite3").as_uri()+"?mode=ro", uri=True) as db:
            mode = route(db, registration, policy)
        if mode is None:
            return
        args = ["after", registration]
    if mode not in ("audio", "cover"):
        raise ValueError("unsupported adapter")
    sys.argv = [mode+"-cycle", *args]
    sys.path[:0] = [str(release / ("fanren-"+mode)), str(root / "cycle")]
    if mode == "audio":
        from warm import overlay_env
        os.environ.update(overlay_env(os.environ))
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
