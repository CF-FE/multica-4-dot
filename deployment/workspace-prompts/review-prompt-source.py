"""Render maintenance text or verify it against the live cloud-work fields."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parent
WORKSPACE = "e25be43b-82b6-419d-9085-bb5c5700b1af"


def cli_json(*args):
    command = ["multica", "--workspace-id", WORKSPACE, *args, "--output", "json"]
    return json.loads(subprocess.check_output(command))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("render", "check"))
    parser.add_argument("id", nargs="?", help="Reviewer or workflow ID for render")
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
    reviewer_texts = dict.fromkeys(reviewers, reviewer_text)
    if args.command == "render":
        payloads = reviewer_texts | workflow_texts
        if args.id not in payloads:
            parser.error(f"Unknown review configuration ID {args.id}")
        sys.stdout.buffer.write(payloads[args.id].encode("utf-8"))
        return

    for reviewer_id, expected in reviewer_texts.items():
        agent = cli_json("agent", "get", reviewer_id)
        role = reviewers[reviewer_id]
        if agent["id"] != reviewer_id or agent["instructions"] != expected:
            raise SystemExit(f"{reviewer_id}: reviewer instructions differ")
        if agent["model"] != role["model"] or agent["description"] != role["description_after"]:
            raise SystemExit(f"{reviewer_id}: reviewer model or description differs")
        report(reviewer_id, expected)

    for workflow_id, expected in workflow_texts.items():
        workflow = cli_json("workflow", "get", workflow_id)
        review_step, = (step for step in workflow["steps"] if step["status_key"] == "in_review")
        if workflow["id"] != workflow_id or review_step["instructions"] != expected:
            raise SystemExit(f"{workflow_id}: workflow review instructions differ")
        report(workflow_id, expected)


def report(object_id, text):
    print(f"{object_id} {len(text)} {hashlib.sha256(text.encode('utf-8')).hexdigest()}")


if __name__ == "__main__":
    main()
