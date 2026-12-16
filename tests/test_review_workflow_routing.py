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
