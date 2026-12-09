"""Read the existing card and prepare the standard project registrar's arguments."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import sys

from .intake import prepare_standard
from .managed import _uuid
from .observe import require, Unverified


def native(workspace, *args):
    cmd = ["multica", "--workspace-id", workspace, *args, "--output", "json"]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=45, check=True)
    if args[:3] == ("issue", "comment", "list"):
        require(not result.stderr.strip(), "thread_incomplete")
    return json.loads(result.stdout)


def prepare_card(enrollments, card, request=None, parent=None, read=native):
    require(_uuid(card) or re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,63}-[0-9]{1,18}", card), "card")
    workspace, = {entry["workspace_id"] for entry in enrollments.values()}
    require(_uuid(workspace), "workspace")
    issue = read(workspace, "issue", "get", card)
    require(card in (issue["id"], issue.get("identifier")) and _uuid(issue["id"])
            and issue["workspace_id"] == workspace and issue["project_id"] in enrollments, "outside_project")
    project_id = issue["project_id"]
    entry = enrollments[project_id]
    require(_uuid(project_id) and entry["project_id"] == project_id, "project")
    require(issue.get("status") and issue["status"] not in ("done","cancelled"), "inactive_issue")
    project = read(workspace, "project", "get", project_id)
    if not parent:
        require(request is not None, "request_required")
        return prepare_standard(request, entry, project, issue)
    require(_uuid(parent), "parent")
    rows = read(workspace, "issue", "comment", "list", issue["id"], "--thread", parent)
    anchor, = [row for row in rows if row["id"] == parent]
    require(datetime.fromisoformat(anchor["created_at"]) > datetime.fromisoformat(entry["standard"]["after_utc"]),
            "outside_cutover")
    # The CLI omits null deleted_at. The Worker independently reads the native thread.
    thread = dict(complete=True, workspace_id=workspace, project_id=project_id, issue_id=issue["id"],
                  instance_id=entry["instance_id"], thread_id=parent,
                  comments=[{"deleted_at": None, **row} for row in rows])
    return prepare_standard(request, entry, project, issue, thread=thread, parent_id=parent)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("card")
    parser.add_argument("--parent", help="Recover both calls from this saved direct parent")
    parser.add_argument("--enrollments", type=Path, default=Path(__file__).resolve().parents[1]
                        / "docs/v2/t5-standard-enrollments.json")
    options = parser.parse_args()
    try:
        print(json.dumps(prepare_card(json.loads(options.enrollments.read_text()), options.card,
                                     None if options.parent else json.load(sys.stdin), options.parent),
                         ensure_ascii=False, allow_nan=False))
    except (Unverified, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        parser.error(str(error) if isinstance(error, Unverified) else "original_card_unverified")
