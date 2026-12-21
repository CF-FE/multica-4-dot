"""Render workflow text and verify each reviewer's own live responsibilities."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
WORKSPACE = "e25be43b-82b6-419d-9085-bb5c5700b1af"
QUALITY_TEAM = "a6e2a426-e1d8-4e2d-ae90-118567d5f536"


def check_review(workflow, workflow_id, expected):
    steps = workflow["steps"]
    reviews = [step for step in steps if step["status_key"] == "in_review"]
    if workflow["id"] != workflow_id or len(reviews) != 1:
        raise SystemExit(f"{workflow_id}: expected one in_review step on the requested workflow")
    step = reviews[0]
    if step.get("handler") != {"type": "squad", "id": QUALITY_TEAM}:
        raise SystemExit(f"{workflow_id}: review handler differs from the quality squad")
    if step.get("route_by_instructions") is not True or step.get("next_status_key") or step.get("back_status_key"):
        raise SystemExit(f"{workflow_id}: expected instruction routing without fixed next/back")
    if step.get("instructions") != expected:
        raise SystemExit(f"{workflow_id}: workflow review instructions differ")
    missing = set(re.findall(r"\{\{status:([^}]+)\}\}", expected)) - {s["status_key"] for s in steps}
    if missing:
        raise SystemExit(f"{workflow_id}: unavailable review statuses: {sorted(missing)}")


def cli_json(*args):
    command = ["multica", "--workspace-id", WORKSPACE, *args, "--output", "json"]
    return json.loads(subprocess.check_output(command))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("render", "check"))
    parser.add_argument("id", nargs="?", help="Workflow ID for render")
    args = parser.parse_args()
    if (args.command == "render") != (args.id is not None):
        parser.error("render requires an ID; check verifies all configured IDs")

    reviewers = json.loads((ROOT / "dsh-reviewers.json").read_bytes())
    workflows = json.loads((ROOT / "review-workflows.json").read_bytes())
    reviewer_text = (ROOT / "dsh-reviewer.txt").read_bytes().decode("utf-8").removesuffix("\n")

    workflow_texts = {
        workflow_id: "\n".join(workflows["paragraphs"][key] for key in order)
        for workflow_id, order in workflows["workflows"].items()
    }
    if args.command == "render":
        if args.id not in workflow_texts:
            parser.error("render accepts workflow IDs only")
        sys.stdout.buffer.write(workflow_texts[args.id].encode("utf-8"))
        return

    for reviewer_id, role in reviewers.items():
        agent = cli_json("agent", "get", reviewer_id)
        expected = reviewer_text
        if role.get("audio_review"):
            audio = ROOT.parent / "dsh-ops/audio-review-instructions.md"
            expected += "\n\n" + audio.read_text(encoding="utf-8").removesuffix("\n")
        expected += "\n\n" + (ROOT / "dsh-reviewer-fanren.txt").read_text(encoding="utf-8")
        if agent["id"] != reviewer_id or agent["instructions"] != expected:
            raise SystemExit(f"{reviewer_id}: reviewer instructions differ")
        if agent["model"] != role["model"] or agent["description"] != role["description"]:
            raise SystemExit(f"{reviewer_id}: reviewer model or description differs")
        report(reviewer_id, expected)

    for workflow_id, expected in workflow_texts.items():
        workflow = cli_json("workflow", "get", workflow_id)
        check_review(workflow, workflow_id, expected)
        report(workflow_id, expected)


def report(object_id, text):
    print(f"{object_id} {len(text)} {hashlib.sha256(text.encode('utf-8')).hexdigest()}")


if __name__ == "__main__":
    main()
