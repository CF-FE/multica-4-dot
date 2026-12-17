"""Install the local old-writer interlock on mac-work without claiming any work."""
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cycle import CLAIM_TRIGGER, require

ROOT = Path("/Users/ghy/.config/decision-service/fanren-cover")


def install(path):
    require(path.resolve(strict=True) == path and path.is_file(), "expected an existing local ledger")
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        counts = db.execute("SELECT state,count(*) FROM slots GROUP BY state").fetchall()
        existing = db.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name='fanren_cover_guard_v1'"
        ).fetchone()
        if existing:
            require(existing[0] == CLAIM_TRIGGER, "interlock mismatch")
            return "present", counts
        backup = path.with_suffix(".before-guard-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
        backup.touch(mode=0o600, exist_ok=False)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src, \
             closing(sqlite3.connect(backup)) as dest:
            src.backup(dest)
            require(dest.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                    and dest.execute("SELECT state,count(*) FROM slots GROUP BY state").fetchall() == counts,
                    "invalid backup")
        db.execute(CLAIM_TRIGGER)
        return str(backup), counts


if __name__ == "__main__":
    os.umask(0o077)
    active = (ROOT / "production/active").read_text().strip()
    require(len(active) == 64 and all(c in "0123456789abcdef" for c in active), "invalid release")
    deployed = ROOT / "production" / active / "fanren-cover/cycle.py"
    require(deployed.read_bytes() == Path(__file__).with_name("cycle.py").read_bytes()
            and (ROOT.parent.parent / "authorization-guard/guard_writer.py").is_file(), "guarded release not active")
    print(install(ROOT / "cover/slots.sqlite3"))
    print("verified", sha256(CLAIM_TRIGGER.encode()).hexdigest())
