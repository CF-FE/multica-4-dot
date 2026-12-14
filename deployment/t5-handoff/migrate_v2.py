"""Print a cutovers.json candidate from the archived v2 project and pilot files."""
import argparse
import json
from pathlib import Path

from t5_handoff.observe import Unverified, require


def migrate(old, pilots):
    """Import historical hashes and ownership receipts."""
    require(type(old["schema_version"]) is int and old["schema_version"] == 2, "invalid_migration")
    require(isinstance(pilots, list), "invalid_pilot")
    state = dict(schema_version=3, projects={}, history={}, pilots={}, workspaces={}, delegations={})
    for item in pilots:
        require(item["action"] == "t5-receipt-check" and item["endpoint"] == "accepted", "invalid_pilot")
        jobs = state["pilots"].setdefault(item["project_id"], {})
        require(item["job_id"] not in jobs, "duplicate_pilot")
        jobs[item["job_id"]] = item["payload_hash"]
    for project, entry in old["projects"].items():
        jobs = state["pilots"].get(project, {})
        require(all(jobs.get(job) == payload_hash for job, payload_hash in entry.get("pilot_jobs", {}).items()),
                "missing_pilot")
        if "standard" not in entry:
            require(entry["mode"] == "drain" and jobs, "unresolved_cutover")
            continue
        require(entry["old_writer_stopped"] is True and entry["cutover_ref"], "no_cutover")
        state["projects"][project] = dict(generation=1, **{key: entry[key] for key in (
            "workspace_id", "instance_id", "mode", "cutover_ref", "standard")})
    return state


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", type=Path, help="Archived v2 projects.json")
    parser.add_argument("pilots", type=Path, help="Archived t5-reply-pilots.json")
    args = parser.parse_args()
    try:
        print(json.dumps(migrate(json.loads(args.projects.read_bytes()), json.loads(args.pilots.read_bytes())),
                         ensure_ascii=False, sort_keys=True, allow_nan=False))
    except (OSError, KeyError, TypeError, ValueError, Unverified) as error:
        parser.error(f"invalid migration input ({str(error) if isinstance(error, Unverified) else type(error).__name__})")
