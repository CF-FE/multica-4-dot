"""Stop new handoffs for a project. Keep original receipts and protect every prior route."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from t5_handoff.routing import change


def drain(state, routing, config, project):
    with (state / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = json.loads(config.read_bytes())
        entry = data["projects"][project]
        if entry["mode"] not in ("managed","drain"):
            raise ValueError("project is not managed")
        entry["mode"] = "drain"
        with tempfile.NamedTemporaryFile(mode="w", dir=config.parent, delete=False) as tmp:
            json.dump(data,tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name,config)
        for path in (routing / "bindings").glob("*.json"):
            value = json.loads(path.read_bytes())
            if value["project_id"] == project and value["mode"] in ("prepared","managed"):
                value = change(routing, value, dict(value, mode="drain",generation=value["generation"]+1))
                print(value["job_id"], value["mode"], value["generation"])
        with sqlite3.connect((state/"state.db").as_uri()+"?mode=rw",uri=True) as db:
            db.execute("UPDATE jobs SET due=0 WHERE project=?", (project,))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    args=parser.parse_args()
    drain(Path("/var/lib/t5-handoff"),Path("/var/lib/t5-routing"),Path("/var/lib/t5-handoff/cutovers.json"),args.project)
