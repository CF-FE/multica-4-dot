from datetime import datetime, timezone
import unittest

from multica_backend.wakeup_plan import WakeupPlanError, build_plan


NOW = datetime(2026, 12, 12, 9, 0, tzinfo=timezone.utc)
TASK = "7dc3f041-4ca1-4a2a-9396-1cd234567ac0"


class WakeupPlanTests(unittest.TestCase):
    def test_at_uses_utc_and_omits_expiry(self):
        self.assertEqual(
            build_plan({"kind": "at", "at": "2026-12-12T17:07:05.03+08:00"}, NOW),
            {"kind": "at", "mode": "once", "at": "2026-12-12T09:07:05.030000Z"},
        )

    def test_at_rejects_missing_offset_past_and_invalid_values(self):
        for value in (None, 1733994520, "2026-12-12T17:07:05", "2026-12-12T09:00:00Z",
                      "2026-12-12T08:59:59Z", "2027-12-12T09:00:01Z", "2026-02-30T09:00:00Z",
                      "2026-12-12T17:07:05+00:99", "0001-01-01T01:00:00+23:00"):
            with self.subTest(value=value), self.assertRaises(WakeupPlanError):
                build_plan({"kind": "at", "at": value}, NOW)

    def test_task_terminal_filters_one_run_and_ends_quietly_by_default(self):
        self.assertEqual(build_plan({
            "kind": "task_terminal", "task_id": TASK.upper(), "events": ["task.failed", "task.completed"],
        }, NOW), {
            "kind": "event", "mode": "once", "filter_task_id": TASK,
            "event_types": ["task.completed", "task.failed"], "expires_in_seconds": 86_400,
            "on_timeout": "end",
        })
        self.assertEqual(build_plan({
            "kind": "task_terminal", "task_id": TASK, "events": ["task.cancelled"], "expires_in_seconds": 60,
        }, NOW)["expires_in_seconds"], 60)

    def test_terminal_filter_rejects_unbounded_and_untyped_inputs(self):
        plan = {"kind": "task_terminal", "task_id": TASK, "events": ["task.completed"]}
        for fields in (
            {"task_id": None}, {"task_id": TASK.replace("-", "")}, {"task_id": "{"+TASK+"}"},
            {"events": []}, {"events": "task.failed"}, {"events": [{}]}, {"events": ["task.running"]},
            {"events": ["comment.created"]}, {"events": ["task.failed", "task.failed"]},
            {"expires_in_seconds": 0}, {"expires_in_seconds": True}, {"expires_in_seconds": 31_536_001},
            {"on_timeout": "wake"},
        ):
            with self.subTest(fields=fields), self.assertRaises(WakeupPlanError):
                build_plan({**plan, **fields}, NOW)

    def test_repeating_rules_require_an_explicit_small_cap(self):
        plan = {"kind": "every", "interval_seconds": 900, "max_fires": 4}
        self.assertEqual(build_plan(plan, NOW), {**plan, "mode": "continuous"})
        for fields in ({"interval_seconds": 899}, {"interval_seconds": 900.0},
                       {"max_fires": 0}, {"max_fires": 5}, {"max_fires": True}, {"max_fires": None},
                       {"mode": "once"}, {"cron_expression": "* * * * *"}):
            with self.subTest(fields=fields), self.assertRaises(WakeupPlanError):
                build_plan({**plan, **fields}, NOW)
        with self.assertRaises(WakeupPlanError):
            build_plan({"kind": "every", "interval_seconds": 900}, NOW)

    def test_mixed_or_forbidden_fields_fail_closed(self):
        for value in ([], {"kind": []}, {"kind": "cron"}, {"kind": "event"}, {"kind": "at", "at": NOW},
                      {"kind": "at", "at": "2026-12-12T09:15:00Z", "after_seconds": 15},
                      {"kind": "at", "at": "2026-12-12T09:15:00Z", "expires_in_seconds": 120},
                      {"kind": "at", "at": "2026-12-12T09:15:00Z", "agent_id": TASK}):
            with self.subTest(value=value), self.assertRaises(WakeupPlanError):
                build_plan(value, NOW)
        with self.assertRaises(WakeupPlanError):
            build_plan({"kind": "at", "at": "2026-12-12T09:15:00Z"}, NOW.replace(tzinfo=None))
