import json
from pathlib import Path
import runpy
import unittest


PROMPTS = Path(__file__).resolve().parents[1] / "deployment/workspace-prompts"
SOURCE = runpy.run_path(str(PROMPTS / "review-prompt-source.py"))


class ReviewRoutingTest(unittest.TestCase):
    def setUp(self):
        self.step = {
            "status_key": "in_review",
            "instructions": "通过后进入 {{status:done}}",
            "handler": {"type": "squad", "id": SOURCE["QUALITY_TEAM"]},
            "route_by_instructions": True,
        }
        self.workflow = {"id": "review", "steps": [self.step, {"status_key": "done"}]}

    def test_team_requires_leader_and_member_delivery(self):
        check = SOURCE["check_team"]
        config = {"id": "mac", "role": "review"}
        team = dict(id=SOURCE["QUALITY_TEAM"], workspace_id=SOURCE["WORKSPACE"],
                    leader_id="win", handoff_mode="leader", instructions="dispatch")
        members = [dict(member_type="agent", member_id="win", role="leader"),
                   dict(member_type="agent", member_id="mac", role="review")]
        rows = [dict(member_id=m["member_id"], is_leader=m["role"] == "leader",
                     brief="dispatch") for m in members]
        briefs = dict(handoff_mode="leader", briefs=rows)
        check(team, members, briefs, config, "dispatch")
        for changed in (rows[:1], [rows[0], dict(rows[1], brief="stale")],
                        [rows[0], dict(rows[1], is_leader=True)]):
            with self.assertRaises(SystemExit):
                check(team, members, dict(briefs, briefs=changed), config, "dispatch")
        for change in (dict(handoff_mode="direct"), dict(instructions="dispatch dispatch")):
            with self.assertRaises(SystemExit):
                check(dict(team, **change), members, briefs, config, "dispatch")

    def test_mac_rejects_wrong_runtime_permissions_or_missing_skill(self):
        config = json.loads((PROMPTS / "mac-reviewer.json").read_text())
        check = SOURCE["check_mac"]
        ws = SOURCE["WORKSPACE"]
        agent = dict(config["agent"], workspace_id=ws, id=config["id"], instructions="expected",
                     invocation_targets=[dict(target_type="workspace", target_id=ws)])
        skills = [dict(name=name, enabled=True) for name in config["skills"]]
        check(config, agent, skills, "expected")
        check(config, dict(agent, model="gpt-6.1-terra", thinking_level=""), skills, "expected")
        check(config, dict(agent, model="other", thinking_level="medium"), skills, "expected")
        for change in (dict(runtime_id="other"), dict(custom_args=[]), dict(invocation_targets=[]),
                       dict(permission_mode="private"), dict(instructions="old")):
            with self.assertRaises(SystemExit):
                check(config, dict(agent, **change), skills, "expected")
        with self.assertRaises(SystemExit):
            check(config, agent, skills[:-1], "expected")

    def test_fixed_or_missing_routing_rejected_even_when_instructions_match(self):
        check = SOURCE["check_review"]
        check(self.workflow, "review", self.step["instructions"])
        for change in ({"route_by_instructions": False}, {"next_status_key": "done"},
                       {"back_status_key": "in_progress"}, {"handler": {"type": "none"}}):
            with self.subTest(change=change), self.assertRaises(SystemExit):
                changed = dict(self.workflow, steps=[dict(self.step, **change), self.workflow["steps"][1]])
                check(changed, "review", self.step["instructions"])

    def test_missing_reference_rejected(self):
        self.workflow["steps"].pop()
        with self.assertRaisesRegex(SystemExit, "unavailable.*done"):
            SOURCE["check_review"](self.workflow, "review", self.step["instructions"])

    def test_every_review_includes_one_common_route_with_all_outcomes(self):
        data = json.loads((PROMPTS / "review-workflows.json").read_text())
        for workflow, keys in data["workflows"].items():
            with self.subTest(workflow=workflow):
                self.assertEqual(keys.count("review_routes"), 1)
                for status in ("done", "in_progress", "in_review", "blocked"):
                    self.assertIn("{{status:" + status + "}}", data["paragraphs"]["review_routes"])

    def test_fanren_member_return_is_distinct_from_status_owner_note(self):
        data = json.loads((PROMPTS / "review-workflows.json").read_text())
        keys = data["workflows"]["4a2e1770-6805-458e-9fca-13a026a21a6d"]
        text = "\n".join(data["paragraphs"][key] for key in keys)
        self.assertNotIn("审核报告用 /note 留档", text)
        self.assertIn("仅 fanren-work 团队派审的受派成员用普通回复", text)
        self.assertIn("具名主审用 /note 留档", text)
        self.assertIn("运行时验证项目沿用原有 /note", text)
        for name in ("quality-routing.txt", "mac-reviewer.txt", "dsh-reviewer-fanren.txt"):
            instructions = (PROMPTS / name).read_text()
            for term in ("普通回复", "现任队长本人", "在途"):
                self.assertIn(term, instructions, name)
