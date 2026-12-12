"""Exercise the native Wakeup read contract through the loopback HTTP adapter."""

import json
import unittest
from uuid import UUID

from multica_backend.native_operations import NativeOperationError
from multica_backend.wakeup_read import read_wakeup
from test_native_operations import (
    AGENT, HIDDEN, HISTORY_PATH, ISSUE, ISSUE_PATH, NEW_RUN, OTHER, PROJECT, PROJECT_PATH, RUN, USER, WS,
    fixture, issue_row, project_row, run_row,
)


WAKEUP, SECOND, PARENT = (str(UUID(int=n)) for n in (34, 35, 36))
RULE_PATH = ISSUE_PATH + "/wakeups"
RUNS_PATH = RULE_PATH + f"/{WAKEUP}/runs"
EXPECTED_SCOPE = {"workspace_id": WS, "project_id": PROJECT, "issue_id": ISSUE}
AT = "2026-12-12T08:46:50.993649Z"
CTX_MARKER = "unblock.v1:" + "a" * 64


def rule(**changes):
    return {
        "id": WAKEUP, "workspace_id": WS, "issue_id": ISSUE, "agent_id": AGENT,
        "created_by": USER, "created_by_agent": False, "source_task_id": None,
        "parent_comment_id": PARENT, "instruction": HIDDEN,
        "kind": "event", "mode": "once", "event_types": ["issue.status_changed"],
        "condition": {"type": "issue_field", "field": "status", "value": HIDDEN},
        "enabled": False, "revision": 1, "fire_count": 1, "last_task_id": RUN,
        "last_task_status": "completed", "last_error": HIDDEN,
        "created_at": AT, "updated_at": "2026-12-12T08:52:17.95752Z",
        "disabled_at": "2026-12-12T08:52:17.95752Z", "next_fire_at": None,
        "expires_at": "2026-12-12T08:47:50.990726Z", "expiry_seconds": 60, "on_timeout": "end",
        "paused_reason": None, **changes,
    }


def recovery(**changes):
    return json.dumps({
        "type": "pickup-review.v1", "instance_id": "fixture", "issuer": USER, **EXPECTED_SCOPE,
        "thread_id": PARENT, "coordinator_id": AGENT, "marker": CTX_MARKER, **changes,
    }) + "\n" + HIDDEN


def run(run_id=RUN, **changes):
    return {
        "id": run_id, "status": "completed", "triggers": ["condition.met"],
        "created_at": "2026-12-12T08:47:13Z", "started_at": "2026-12-12T08:47:15Z",
        "completed_at": "2026-12-12T08:48:43Z", "commented": True,
        "checkin_note": HIDDEN, **changes,
    }


class WakeupReadTest(unittest.TestCase):
    def read(self, adapter, tool, **args):
        return read_wakeup(adapter(), tool, {**EXPECTED_SCOPE, **args})

    def test_list_projects_only_safe_fields_and_exact_recovery_hint(self):
        rows = [
            rule(instruction=recovery()),
            rule(id=SECOND, condition=None, kind="at", enabled=True, fire_count=0,
                 created_at="2026-12-12T16:46:50.993649+08:00", last_task_id=NEW_RUN,
                 last_task_status="deferred", next_fire_at="2026-12-12T18:00:00+08:00"),
        ]
        with fixture({("GET", RULE_PATH): rows, ("GET", HISTORY_PATH): [run_row(), run_row(NEW_RUN)]}) as (adapter, calls, _):
            result = self.read(adapter, "list_issue_wakeups")
        self.assertTrue(result["complete"])
        self.assertNotIn(HIDDEN, json.dumps(result))
        first, second = result["wakeups"]
        self.assertEqual(first["recovery_hint"], {
            "kind": "workspace_pickup", "marker": CTX_MARKER, "verified": False,
        })
        self.assertEqual((first["wakeup_id"], first["agent_id"], first["parent_comment_id"]),
                         (WAKEUP, AGENT, PARENT))
        self.assertEqual((first["status"], first["fire_count"], first["last_run_id"]), ("inactive", 1, RUN))
        self.assertIsNone(first["next_fire_at"])
        self.assertEqual(second["next_fire_at"], "2026-12-12T10:00:00Z")
        self.assertEqual(second["created_at"], AT)
        self.assertTrue(second["last_run_in_flight"])
        self.assertFalse(second["last_run_unavailable"])
        self.assertEqual([row[1] for row in calls].count(f"/api/agents/{AGENT}"), 1)
        self.assertEqual([row[1] for row in calls].count(HISTORY_PATH), 1)
        self.assertTrue(all(method == "GET" for method, *_ in calls))

    def test_get_uses_native_visible_list_and_does_not_accept_scope_mismatch(self):
        with fixture({("GET", RULE_PATH): [rule()]}) as (adapter, calls, _):
            result = self.read(adapter, "get_issue_wakeup", wakeup_id=WAKEUP.upper())
            with self.assertRaisesRegex(NativeOperationError, "wakeup_not_found"):
                self.read(adapter, "get_issue_wakeup", wakeup_id=SECOND)
            with self.assertRaisesRegex(NativeOperationError, "invalid_arguments"):
                self.read(adapter, "get_issue_wakeup", wakeup_id="../wakeups")
        self.assertEqual(result["wakeup"]["wakeup_id"], WAKEUP)
        self.assertTrue(all(method == "GET" for method, *_ in calls))
        self.assertNotIn(("GET", RULE_PATH + "/" + WAKEUP, WS, None), calls)

    def test_moved_issue_and_private_project_require_current_native_scope(self):
        with fixture({("GET", ISSUE_PATH): issue_row() | {"project_id": OTHER},
                      ("GET", RULE_PATH): [rule()]}) as (adapter, calls, _):
            with self.assertRaisesRegex(NativeOperationError, "scope_mismatch"):
                self.read(adapter, "list_issue_wakeups")
            self.assertNotIn(("GET", RULE_PATH, WS, None), calls)
        with fixture({("GET", PROJECT_PATH): project_row() | {"visibility": "private"},
                      ("GET", PROJECT_PATH + "/members"): {"members": [], "total": 0},
                      ("GET", RULE_PATH): [rule()]}) as (adapter, calls, _):
            with self.assertRaisesRegex(NativeOperationError, "scope_unavailable"):
                self.read(adapter, "list_issue_wakeups")
            self.assertNotIn(("GET", RULE_PATH, WS, None), calls)

    def test_hidden_target_is_not_exposed_or_used_to_fetch_history(self):
        with fixture({("GET", RULE_PATH): [rule(agent_id=OTHER), rule(id=SECOND)],
                      ("GET", f"/api/agents/{OTHER}"): (403, {"error": HIDDEN}),
                      ("GET", RUNS_PATH): [run()]}) as (adapter, calls, _):
            result = self.read(adapter, "list_issue_wakeups")
            for tool in ("get_issue_wakeup", "list_issue_wakeup_runs"):
                with self.subTest(tool=tool), self.assertRaisesRegex(NativeOperationError, "wakeup_not_found"):
                    self.read(adapter, tool, wakeup_id=WAKEUP)
            self.assertNotIn(("GET", RUNS_PATH, WS, None), calls)
        self.assertFalse(result["complete"])
        self.assertEqual([row["wakeup_id"] for row in result["wakeups"]], [SECOND])
        self.assertNotIn(OTHER, json.dumps(result))
        self.assertNotIn(WAKEUP, json.dumps(result))

    def test_rule_and_history_reject_contradictory_rows(self):
        for rows in ([rule(issue_id=OTHER)], [rule(project_id=OTHER)], [rule(), rule()],
                     [rule(enabled=1)], [rule(created_at="2026-12-12T08:46:50")]):
            with self.subTest(rows=rows), fixture({("GET", RULE_PATH): rows}) as (adapter, _, __):
                with self.assertRaises(NativeOperationError):
                    self.read(adapter, "list_issue_wakeups")
        for rows in ([run(), run()], [run(project_id=OTHER)], [run(wakeup_id=SECOND)],
                     [run()] * 11, [run(commented="true")]):
            with self.subTest(rows=rows), fixture({("GET", RULE_PATH): [rule()], ("GET", RUNS_PATH): rows}) as (adapter, _, __):
                with self.assertRaises(NativeOperationError):
                    self.read(adapter, "list_issue_wakeup_runs", wakeup_id=WAKEUP)

    def test_history_exposes_latest_direct_runs_and_last_merged_run(self):
        history = [run(str(UUID(int=n))) for n in range(40, 50)]
        with fixture({("GET", RULE_PATH): [rule()], ("GET", RUNS_PATH): history,
                      ("GET", HISTORY_PATH): [run_row()] + [run_row(row["id"]) for row in history]}) as (adapter, calls, _):
            result = self.read(adapter, "list_issue_wakeup_runs", wakeup_id=WAKEUP)
        self.assertEqual(result["last_run_id"], RUN)
        self.assertEqual(result["history_limit"], 10)
        self.assertTrue(result["older_runs_may_exist"])
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["runs"]), 10)
        self.assertEqual(result["runs"][0]["triggers"], ["condition.met"])
        self.assertEqual(result["runs"][0]["started_at"], "2026-12-12T08:47:15Z")
        self.assertNotIn(HIDDEN, json.dumps(result))
        self.assertLess(calls.index(("GET", RULE_PATH, WS, None)), calls.index(("GET", RUNS_PATH, WS, None)))
        self.assertEqual([row[1] for row in calls].count(HISTORY_PATH), 1)

    def test_history_rechecks_the_recipient_of_each_prior_run(self):
        timeline = [run_row(RUN), (run_row(NEW_RUN) | {"agent_id": OTHER})]
        with fixture({("GET", RULE_PATH): [rule()], ("GET", RUNS_PATH): [run(RUN), run(NEW_RUN)],
                      ("GET", HISTORY_PATH): timeline,
                      ("GET", f"/api/agents/{OTHER}"): (403, {"error": HIDDEN})}) as (adapter, _, __):
            result = self.read(adapter, "list_issue_wakeup_runs", wakeup_id=WAKEUP)
        self.assertFalse(result["complete"])
        self.assertEqual([(row["run_id"], row["agent_id"]) for row in result["runs"]], [(RUN, AGENT)])
        self.assertNotIn(NEW_RUN, json.dumps(result))

    def test_inaccessible_last_run_id_is_hidden_across_all_three_reads(self):
        cases = (
            [run_row(NEW_RUN, agent_id=OTHER)], [run_row(NEW_RUN, restricted=True)], [],
        )
        current = rule(last_task_id=NEW_RUN, last_task_status="deferred")
        for timeline in cases:
            with self.subTest(timeline=timeline), fixture({
                ("GET", RULE_PATH): [current], ("GET", RUNS_PATH): [run(NEW_RUN)],
                ("GET", HISTORY_PATH): timeline, ("GET", f"/api/agents/{OTHER}"): (403, {"error": HIDDEN}),
            }) as (adapter, _, __):
                listed = self.read(adapter, "list_issue_wakeups")
                detail = self.read(adapter, "get_issue_wakeup", wakeup_id=WAKEUP)
                history = self.read(adapter, "list_issue_wakeup_runs", wakeup_id=WAKEUP)
            self.assertNotIn(NEW_RUN, json.dumps((listed, detail, history)))
            self.assertFalse(listed["complete"])
            self.assertFalse(history["complete"])
            self.assertEqual(history["runs"], [])
            self.assertTrue(history["last_run_unavailable"])
            for projected in (listed["wakeups"][0], detail["wakeup"]):
                self.assertTrue(projected["last_run_unavailable"])
                self.assertTrue(projected["last_run_in_flight"])
                self.assertIsNone(projected["last_run_status"])

    def test_marked_origin_cannot_be_inferred_from_unbound_header(self):
        rows = [
            rule(instruction=recovery(project_id=OTHER)),
            rule(id=SECOND, instruction=recovery(), created_by_agent=True),
        ]
        with fixture({("GET", RULE_PATH): rows}) as (adapter, _, __):
            result = self.read(adapter, "list_issue_wakeups")
        self.assertEqual([row["recovery_hint"] for row in result["wakeups"]], [None, None])
        self.assertNotIn(CTX_MARKER, json.dumps(result))

    def test_cloud_marker_is_an_unverified_hint_and_spent_state_is_distinct(self):
        marker = "dot-wakeup.v1:" + "b" * 64
        pending = rule(disabled_at=None, fire_count=0, last_task_id=None, last_task_status=None,
                       instruction=marker + "\n" + HIDDEN)
        with fixture({("GET", RULE_PATH): [pending, rule(id=SECOND, instruction=marker)]}) as (adapter, _, __):
            result = self.read(adapter, "list_issue_wakeups")
        first, second = result["wakeups"]
        self.assertEqual(first["recovery_hint"], {"kind": "cloud_followup", "marker": marker, "verified": False})
        self.assertTrue(first["pending_possible"])
        self.assertIsNone(second["recovery_hint"])
        self.assertFalse(second["pending_possible"])
        self.assertNotIn(HIDDEN, json.dumps(result))


if __name__ == "__main__":
    unittest.main()
