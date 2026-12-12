"""Read native bindings and check scope separation. Never grants authority or opens a writer."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from production_cycle.engine import require, route_snapshot


def inspect(workspace, projects, read):
    require(projects and len(set(projects)) == len(projects), "expected distinct project IDs")
    bindings = []
    for identifier in projects:
        row = read("project", identifier)
        require(row["id"] == identifier and row["workspace_id"] == workspace
                and row["archived_at"] is None and row["lead_type"] == "agent"
                and row["lead_id"], "verify project and active lead")
        agent = read("agent", row["lead_id"])
        require(agent["workspace_id"] == workspace and agent["id"] == row["lead_id"]
                and agent["archived_at"] is None, "verify assigned agent")
        bindings.append(dict(workspace_id=workspace, project_id=identifier, lead_id=agent["id"]))
    # Synthetic route only. No issuer, business scene, grant, adapter or production input.
    rejected = 0
    for source in bindings:
        probe = dict(source, sample_kind="natural", scene="probe")
        for dest in bindings:
            actual = route_snapshot(probe, dest, {"probe": "local"})
            same = source == dest
            require(actual == ("local" if same else None), "project isolation failure")
            rejected += int(not same)
    return dict(mode="directory_only", bindings=bindings, synthetic_foreign_rejected=rejected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=UUID)
    parser.add_argument("projects", nargs="+", type=UUID)
    args = parser.parse_args()

    def native(kind, identifier):
        return json.loads(subprocess.check_output(
            ["multica", "--workspace-id", str(args.workspace), kind, "get", str(UUID(identifier)),
             "--output", "json"], timeout=30))

    print(json.dumps(inspect(str(args.workspace), list(map(str, args.projects)), native)))
