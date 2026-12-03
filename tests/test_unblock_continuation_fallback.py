"""Exercise the registered unblock checkpoint with synthetic native HTTP receipts."""
import json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import test_unblock_native as wire
from unblock.__main__ import run_case


class ContinuationFallbackTest(unittest.TestCase):
    def setUp(self):
        self.native = wire.TestNativeSource()
        self.addCleanup(self.native.doCleanups)
        self.native.setUp()
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "checkpoint.sqlite"
        self.native.registration.update(run_id=wire.RUN, required_evidence=["business"])
        self.native.registration["roles"]["coordinator"]["name"] = "Fixture coordinator"
        self.snapshot = {
            **wire.BASE_SNAPSHOT, "recorded_at": wire.MINUTE_ONE, "due_at": wire.MINUTE_THREE,
            "target": {"id": "fixture:action", "version": "v1", "step": "核对原余项", "acceptance_scope": "issue"},
            "activity": "clear", "evidence": {},
        }
        self.save_summary()

    def save_summary(self):
        self.native.comments[1]["content"] = "/note unblock.v1 " + json.dumps(self.snapshot)

    def original_run(self, status, *, completed_at=None):
        return {
            "id": wire.RUN, "issue_id": wire.ISSUE, "workspace_id": wire.WS,
            "agent_id": wire.SUPPLIER, "status": status, "completed_at": completed_at,
        }

    def tick(self, at=wire.MINUTE_TWO):
        return run_case(self.native.registration, self.native.new_source(), apply=True, db_path=self.db,
                        clock=lambda: datetime.fromisoformat(at))

    def exercise_terminal(self, status):
        self.native.runs[:] = [self.original_run("running")]
        before = self.tick()
        self.assertEqual(before["notification"], "quiet")
        self.assertFalse(self.db.exists())
        self.native.runs[:] = [self.original_run(status, completed_at=wire.MINUTE_TWO)]
        first = self.tick()
        assessment = first["assessment"]
        self.assertEqual(first["hints"], [f"run:{wire.RUN}:{status}"])
        self.assertEqual(assessment["owner_id"], wire.COORDINATOR)
        self.assertEqual(assessment["checkpoint_id"], self.snapshot["checkpoint_id"])
        self.assertFalse(assessment["checkpoint_due"])
        self.assertIsNone(assessment["pickup_ref"])
        self.assertIsNone(assessment["execution_ref"])
        self.assertEqual(first["notification"]["status"], "unknown")
        self.assertEqual(len(self.native.posted), 1)
        posted, = self.native.posted
        self.assertEqual(posted["agent_id"], wire.COORDINATOR)
        self.assertEqual(posted["parent_comment_id"], wire.THREAD)
        self.native.begin_reminder_run()
        self.native.runs.append(self.original_run(status, completed_at=wire.MINUTE_TWO))
        supplement = self.native.add_supplement(32)
        second = self.tick(wire.MINUTE_THREE)
        self.assertTrue(second["assessment"]["checkpoint_due"])
        self.assertEqual(second["hints"], [f"comment:{supplement}", f"run:{wire.RUN}:{status}"])
        self.assertEqual(second["notification"]["status"], "confirmed")
        self.assertEqual(second["notification"]["marker"], first["notification"]["marker"])
        self.assertEqual(second["notification"]["receipt"]["run_id"], wire.REMINDER_RUN)
        self.assertEqual(second["notification"]["receipt"]["state"], "started")
        self.assertEqual(second["assessment"]["state"], "awaiting_pickup")
        self.assertIsNone(second["assessment"]["pickup_ref"])
        self.assertIsNone(second["assessment"]["execution_ref"])
        self.assertEqual(len(self.native.posted), 1)

    def test_failed_run(self):
        self.exercise_terminal("failed")

    def test_cancelled_run(self):
        self.exercise_terminal("cancelled")

    def test_completed_without_handoff_or_action(self):
        self.exercise_terminal("completed")

    def test_signed_pause_preserves_followup_owner_and_resume_condition(self):
        self.native.registration["roles"]["disposition"] = self.native.registration["roles"]["coordinator"].copy()
        self.snapshot["disposition"] = {
            "ref": "fixture:pause", "actor_id": wire.COORDINATOR, "at": wire.MINUTE_ONE,
            "source_scope": {key: wire.SCOPE[key] for key in ("instance_id", "workspace_id", "project_id", "issue_id")},
            "target_id": "fixture:action", "target_version": "v1", "status": "paused", "reason": "已确认无剩余额度",
            "resume_condition": "原有权人给出具名新增授权后复查",
        }
        self.save_summary()
        self.native.runs[:] = [self.original_run("failed", completed_at=wire.MINUTE_TWO)]
        held = self.tick(wire.MINUTE_THREE)
        self.assertEqual(held["notification"], "quiet")
        self.assertEqual(held["assessment"]["next_action"], "hold")
        self.assertEqual(held["assessment"]["owner_id"], wire.COORDINATOR)
        self.assertEqual(held["assessment"]["resume_condition"], self.snapshot["disposition"]["resume_condition"])
        self.assertEqual(self.native.posted, [])
        self.assertFalse(self.db.exists())

    def test_incomplete_original_run_read_does_not_create_reminder(self):
        self.native.runs[:] = [self.original_run("failed", completed_at=wire.MINUTE_TWO)]
        self.native.read_error = (wire.RUNS_PATH, 403)
        held = self.tick(wire.MINUTE_THREE)
        self.assertEqual(held["notification"], "source_unconfirmed")
        self.assertEqual(held["pending"], ["run:multica:forbidden"])
        self.assertEqual(self.native.posted, [])
        self.assertFalse(self.db.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
