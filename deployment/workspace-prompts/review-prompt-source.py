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


def check_team(team, members, briefs, config, routing):
    agents = {m["member_id"]: m["role"] for m in members if m["member_type"] == "agent"}
    if (team["id"] != QUALITY_TEAM or team["workspace_id"] != WORKSPACE
            or team["handoff_mode"] != "leader" or briefs["handoff_mode"] != "leader"
            or agents.get(config["id"]) != config["role"] or team["leader_id"] == config["id"]
            or team["instructions"].count(routing) != 1):
        raise SystemExit("quality team role, handoff or dispatch instructions differ")
    rows = briefs["briefs"]
    if ({r["member_id"] for r in rows} != set(agents)
            or [r["member_id"] for r in rows if r["is_leader"]] != [team["leader_id"]]
            or any(routing not in r["brief"] for r in rows)):
        raise SystemExit("quality team briefs incomplete")


def check_mac(config, agent, skills, prompt):
    expected = dict(config["agent"], id=config["id"], workspace_id=WORKSPACE, instructions=prompt,
                    invocation_targets=[{"target_type": "workspace", "target_id": WORKSPACE}])
    for key, value in expected.items():
        if agent.get(key) != value:
            raise SystemExit(f"Mac reviewer differs: {key}")
    if sorted(s["name"] for s in skills if s["enabled"]) != sorted(config["skills"]):
        raise SystemExit("Mac reviewer skills differ")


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

    config = json.loads((ROOT / "mac-reviewer.json").read_bytes())
    routing = (ROOT / "quality-routing.txt").read_text().rstrip()
    check_team(cli_json("squad", "get", QUALITY_TEAM), cli_json("squad", "member", "list", QUALITY_TEAM),
               cli_json("squad", "briefs", QUALITY_TEAM), config, routing)
    mac = config["id"]
    prompt = (ROOT / "mac-reviewer.txt").read_text().rstrip()
    agent = cli_json("agent", "get", mac)
    check_mac(config, agent, cli_json("agent", "skills", "list", mac), prompt)
    # Model selection is maintained in Multica independently of reviewer permissions.
    print(f"{mac} model={agent.get('model') or 'default'} effort={agent.get('thinking_level') or 'default'}")
    report(QUALITY_TEAM, routing)
    report(mac, prompt)

    binding = json.loads((ROOT.parent / "workspace-safety/attachment-binding.json").read_bytes())
    for reviewer_id, role in reviewers.items():
        agent = cli_json("agent", "get", reviewer_id)
        expected = reviewer_text
        if reviewer_id == binding["agent"]:
            if agent["runtime_id"] != binding["runtime"] or agent["workspace_id"] != binding["workspace"]:
                raise SystemExit(f"{reviewer_id}: attachment runtime differs")
            first, rest = reviewer_text.split("\n\n", 1)
            dedicated = (ROOT / "dsh-review-attachments.txt").read_text().rstrip()
            expected = "\n\n".join((first, dedicated, rest))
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
