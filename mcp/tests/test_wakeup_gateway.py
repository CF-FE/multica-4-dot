"""Exercise Wakeup through Gateway, the native HTTP boundary and the durable request journal."""

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from urllib.parse import urlencode

from multica_backend.gateway import Gateway, Instance, Workspace
from multica_backend.wakeup_write import digest, instruction
from test_native_operations import (
    AGENT, AUTH, HISTORY_PATH, HIDDEN, ISSUE, ISSUE_PATH, OTHER, PROJECT, RUN, USER, WS,
    comment_row, fixture, issue_row, run_row, writes,
)
from test_wakeup_read import AT, PARENT, RULE_PATH, WAKEUP, recovery, rule


INSTANCE = "fixture"
OWNER = "github:1002"
WRITES = frozenset({
    "create_issue_wakeup", "update_issue_wakeup", "disable_issue_wakeup", "trigger_issue_wakeup",
})
SCOPE = {"instance_id": INSTANCE, "workspace_id": WS, "project_id": PROJECT, "issue_id": ISSUE}
RULE = RULE_PATH + "/" + WAKEUP
THREAD = ISSUE_PATH + "/comments?" + urlencode({"thread": PARENT, "tail": 50})


class WakeupNative:
    def __init__(self):
        self.rules = []
        self.drop_create_ack = False
        self.hide_next_list = False
        self.trigger_pending = False

    def list_rules(self, _body):
        if self.hide_next_list:
            self.hide_next_list = False
            return 503, {"error": HIDDEN}
        return list(self.rules)

    def add(self, body):
        now = datetime.now(timezone.utc)
        interval = body.get("interval_seconds")
        expiry = body.get("expires_in_seconds")
        next_fire = body.get("at") if interval is None else utc(now + timedelta(seconds=interval))
        row = rule(
            agent_id=body["agent_id"], parent_comment_id=body["parent_comment_id"], instruction=body["instruction"],
            kind=body["kind"], mode=body["mode"], event_types=body.get("event_types", []),
            condition=body.get("condition"), condition_state="", timezone=body.get("timezone", "UTC"),
            filter_task_id=body.get("filter_task_id"), filter_agent_id=None, filter_actor_type=None,
            filter_actor_id=None, interval_seconds=interval, cron_expression=None, max_fires=body.get("max_fires"),
            enabled=True, fire_count=0, last_task_id=None, last_task_status=None, last_error=None,
            created_at=utc(now), updated_at=utc(now), disabled_at=None, timed_out_at=None, next_fire_at=next_fire,
            expires_at=utc(now + timedelta(seconds=expiry)) if expiry is not None else None,
            expiry_seconds=expiry, on_timeout=body.get("on_timeout"), system_rule=None, customized_at=None,
        )
        self.rules.append(row)
        self.hide_next_list = self.drop_create_ack
        # The issue list adds these two fields, while POST returns the stored rule.
        reply = {key: value for key, value in row.items() if key not in {"created_by_agent", "last_task_status"}}
        return None if self.drop_create_ack else (201, reply)

    def disable(self, _body):
        row = {**self.rules[0], "enabled": False, "disabled_at": AT}
        self.rules[0] = row
        return row

    def update(self, body):
        current = self.rules[0]
        if (current["revision"], current["instruction"]) != (body["revision"], body["expected_instruction"]):
            return 409, {"error": HIDDEN}
        row = {**current, "instruction": body["instruction"]}
        self.rules[0] = row
        return row

    def trigger(self, _body):
        self.trigger_pending = True
        return 204, None

    def routes(self):
        return {
            ("GET", ISSUE_PATH): issue_row(status_category="in_progress"),
            ("GET", THREAD): [comment_row({"content": HIDDEN}, id=PARENT, created_at=AT,
                                         updated_at=AT, deleted_at=None, resolved_at=None, revision=1)],
            ("GET", RULE_PATH): self.list_rules,
            ("GET", HISTORY_PATH): [],
            ("POST", RULE_PATH): self.add,
            ("POST", RULE + "/disable"): self.disable,
            ("PATCH", RULE + "/instruction"): self.update,
            ("POST", RULE + "/trigger"): self.trigger,
        }


def utc(timestamp):
    return timestamp.isoformat().replace("+00:00", "Z")


def create_args(**changes):
    at = (datetime.now(timezone.utc) + timedelta(hours=1)).replace(microsecond=0)
    return {
        **SCOPE, "request_id": str(uuid4()), "parent_id": PARENT, "focus": "handoff",
        "plan": {"kind": "at", "at": utc(at)}, **changes,
    }


def rule_args(revision=1, **changes):
    return {
        **SCOPE, "request_id": str(uuid4()), "wakeup_id": WAKEUP, "expected_revision": revision, **changes,
    }


class WakeupGatewayTest(unittest.TestCase):
    @contextmanager
    def gateway(self, *, enabled=WRITES, configure=None):
        upstream = WakeupNative()
        if configure is not None:
            configure(upstream)
        directory = Workspace(AGENT, None, None, audit_thread_projects=frozenset({PROJECT}))
        instance = Instance("http://127.0.0.1", USER, AUTH, False, frozenset({OWNER}), {WS: directory}, enabled)
        with fixture(upstream.routes()) as (adapter, calls, routes), tempfile.TemporaryDirectory() as tmp:
            def gateway():
                bot = Gateway({INSTANCE: instance}, Path(tmp))
                # Use the same isolated native origin and on-disk action journal after each process restart.
                bot._operations = lambda _instance, _id, **settings: adapter(**settings)
                return bot

            def gate(_ops, _args, action, _token):
                return {"claim": "won", "complete": "done", "abort": "released", "status": "pending"}[action]

            with patch("multica_backend.wakeup_write.reserve", side_effect=gate) as reserve:
                yield gateway, upstream, calls, routes, reserve

    def test_create_readback_and_same_request_replay(self):
        with self.gateway() as (gateway, upstream, calls, _, __):
            args = create_args()
            first = gateway().call(OWNER, "create_issue_wakeup", args)
            duplicate = gateway().call(OWNER, "create_issue_wakeup", args)
            readback = gateway().call(OWNER, "get_issue_wakeup", {**SCOPE, "wakeup_id": WAKEUP})
        self.assertEqual(first["status"], "confirmed", first)
        self.assertEqual(first, duplicate)
        self.assertEqual(len(upstream.rules), 1)
        timer = readback["wakeup"]
        self.assertEqual((timer["wakeup_id"], timer["kind"], timer["mode"], timer["next_fire_at"]),
                         (WAKEUP, "at", "once", args["plan"]["at"]))
        self.assertNotIn(HIDDEN, repr((first, duplicate, readback)))
        [(method, path, workspace, body)] = writes(calls)
        self.assertEqual((method, path, workspace), ("POST", RULE_PATH, WS))
        self.assertEqual((body["agent_id"], body["parent_comment_id"]), (AGENT, PARENT))
        self.assertEqual((body["mode"], body["kind"], body["at"]), ("once", "at", args["plan"]["at"]))
        self.assertTrue(body["instruction"].startswith("dot-wakeup.v1:"))

    def test_new_request_and_focus_do_not_open_a_second_rule_on_the_same_parent(self):
        with self.gateway() as (gateway, upstream, calls, _, __):
            first = gateway().call(OWNER, "create_issue_wakeup", create_args())
            second = gateway().call(OWNER, "create_issue_wakeup", create_args(focus="delivery"))
        self.assertEqual(first["status"], "confirmed", first)
        self.assertIn(second["error"]["code"], {"wakeup_already_pending", "checkpoint_already_covered"})
        self.assertEqual(len(upstream.rules), 1)
        self.assertEqual([path for _, path, _, _ in writes(calls)], [RULE_PATH])

    def test_read_only_instance_and_scope_checks_never_write(self):
        with self.gateway(enabled=frozenset()) as (gateway, _, calls, __, reserve):
            bot = gateway()
            wrong_identity = bot.call("github:other", "list_issue_wakeups", SCOPE)
            self.assertEqual(wrong_identity["error"]["code"], "scope_unavailable")
            denied = bot.call(OWNER, "create_issue_wakeup", create_args())
            self.assertEqual(denied["error"]["code"], "write_capability_disabled")
            self.assertEqual(bot.call(OWNER, "list_issue_wakeups", SCOPE)["wakeups"], [])
            reserve.assert_not_called()
        self.assertFalse(writes(calls))

    def test_other_native_creator_with_cloud_like_marker_cannot_be_managed(self):
        def configure(upstream):
            key = "dot-wakeup.v1:" + digest(INSTANCE, OWNER, WS, PROJECT, ISSUE, PARENT)
            upstream.rules.append(rule(created_by=OTHER, enabled=True, kind="at", disabled_at=None,
                                       instruction=instruction(key, "handoff")))

        with self.gateway(configure=configure) as (gateway, _, calls, __, ___):
            bot = gateway()
            for tool in ("disable_issue_wakeup", "trigger_issue_wakeup", "update_issue_wakeup"):
                with self.subTest(tool=tool):
                    extra = {"focus": "delivery"} if tool == "update_issue_wakeup" else {}
                    result = bot.call(OWNER, tool, rule_args(**extra))
                    self.assertEqual(result["error"]["code"], "wakeup_not_cloud_owned")
        self.assertFalse(writes(calls))

    def test_response_loss_reconciles_original_rule_after_restart(self):
        def configure(upstream):
            upstream.drop_create_ack = True

        with self.gateway(configure=configure) as (gateway, upstream, calls, _, __):
            args = create_args()
            first = gateway().call(OWNER, "create_issue_wakeup", args)
            retry = gateway().call(OWNER, "create_issue_wakeup", args)
            readback = gateway().call(OWNER, "get_issue_wakeup", {**SCOPE, "wakeup_id": WAKEUP})
        self.assertEqual(first["status"], "unknown", first)
        self.assertEqual(retry["status"], "confirmed", retry)
        self.assertEqual(retry["receipt"]["wakeup_id"], WAKEUP)
        self.assertEqual(len(upstream.rules), 1)
        self.assertEqual(readback["wakeup"]["wakeup_id"], WAKEUP)
        self.assertEqual([path for _, path, _, _ in writes(calls)], [RULE_PATH])

    def test_periodic_plan_is_refused_before_native_write(self):
        with self.gateway() as (gateway, _, calls, __, ___):
            result = gateway().call(OWNER, "create_issue_wakeup", create_args(
                plan={"kind": "every", "interval_seconds": 900, "max_fires": 2},
            ))
            self.assertEqual(result["error"]["code"], "periodic_wakeup_not_authorized")
        self.assertFalse(writes(calls))

    def test_disable_rejects_stale_revision_and_reads_native_stop(self):
        with self.gateway() as (gateway, _, calls, __, ___):
            bot = gateway()
            created = bot.call(OWNER, "create_issue_wakeup", create_args())
            self.assertEqual(created["status"], "confirmed", created)
            stale = bot.call(OWNER, "disable_issue_wakeup", rule_args(revision=2))
            self.assertEqual(stale["error"]["code"], "wakeup_revision_changed")
            self.assertEqual([path for _, path, _, _ in writes(calls)], [RULE_PATH])
            stopped = bot.call(OWNER, "disable_issue_wakeup", rule_args())
            self.assertEqual(stopped["status"], "confirmed", stopped)
            readback = bot.call(OWNER, "get_issue_wakeup", {**SCOPE, "wakeup_id": WAKEUP})
        self.assertFalse(readback["wakeup"]["enabled"])
        self.assertEqual(readback["wakeup"]["revision"], 1)
        self.assertEqual([path for _, path, _, _ in writes(calls)], [RULE_PATH, RULE + "/disable"])

    def test_gate_busy_stops_before_native_write(self):
        with self.gateway() as (gateway, _, calls, __, reserve):
            reserve.side_effect = None
            reserve.return_value = "busy"
            result = gateway().call(OWNER, "create_issue_wakeup", create_args())
        self.assertEqual(result["error"]["code"], "wakeup_gate_busy")
        self.assertFalse(writes(calls))

    def test_native_once_event_captured_by_tencent_blocks_cloud_create_while_unstarted(self):
        def configure(upstream):
            upstream.rules.append(rule(instruction=recovery(), disabled_at=None, fire_count=0,
                                       last_task_id=None, last_task_status=None))

        with self.gateway(configure=configure) as (gateway, _, calls, __, ___):
            bot = gateway()
            listed = bot.call(OWNER, "list_issue_wakeups", SCOPE)
            result = bot.call(OWNER, "create_issue_wakeup", create_args())
        self.assertTrue(listed["wakeups"][0]["pending_possible"])
        self.assertEqual(result["error"]["code"], "wakeup_already_pending")
        self.assertFalse(writes(calls))

    def test_ordinary_in_flight_run_blocks_cloud_create(self):
        with self.gateway() as (gateway, _, calls, routes, __):
            routes[("GET", HISTORY_PATH)] = [run_row()]
            result = gateway().call(OWNER, "create_issue_wakeup", create_args())
        self.assertEqual(result["error"]["code"], "issue_run_in_flight")
        self.assertFalse(writes(calls))

    def test_changed_schedule_is_not_a_valid_create_receipt(self):
        with self.gateway() as (gateway, upstream, calls, routes, _):
            def changed(body):
                upstream.add(body)
                upstream.rules[0]["next_fire_at"] = AT
                return None
            routes[("POST", RULE_PATH)] = changed
            args = create_args()
            for _ in range(2):
                self.assertEqual(gateway().call(OWNER, "create_issue_wakeup", args)["status"], "unknown")
        self.assertEqual(len(writes(calls)), 1)

    @patch.dict("os.environ", MULTICA_WAKE_GATE="/fixture")
    def test_pending_rule_protects_existing_dispatch_paths(self):
        enabled = WRITES | {"request_review", "rerun_run", "update_issue", "reply_issue_thread"}
        with self.gateway(enabled=enabled) as (gateway, upstream, calls, _, reserve):
            upstream.rules.append(rule(instruction=recovery(), enabled=True))
            bot = gateway()
            bot.instances["tencent"] = bot.instances[INSTANCE]
            for name, extra in [
                ("rerun_run", {"run_id": RUN}), ("request_review", {"run_id": RUN}),
                ("update_issue", dict(start_run=True, assignee_type="agent", assignee_id=AGENT)),
                ("reply_issue_thread", dict(target_type="agent", target_id=AGENT, content="check",
                                            thread_id=PARENT, parent_id=PARENT)),
            ]:
                result = bot.call(OWNER, name, {**SCOPE, "instance_id": "tencent",
                                                "request_id": str(uuid4()), **extra})
                self.assertEqual(result["error"]["code"], "wakeup_already_pending", name)
            self.assertEqual([c.args[2] for c in reserve.call_args_list], ["claim", "abort"] * 4)
        self.assertFalse(writes(calls))

    def test_resolved_original_comment_blocks_cloud_create(self):
        with self.gateway() as (gateway, _, calls, routes, __):
            routes[("GET", THREAD)][0]["resolved_at"] = AT
            result = gateway().call(OWNER, "create_issue_wakeup", create_args())
        self.assertEqual(result["error"]["code"], "thread_parent_unconfirmed")
        self.assertFalse(writes(calls))

    def test_update_and_trigger_are_proven_by_native_readback(self):
        with self.gateway() as (gateway, upstream, calls, __, ___):
            bot = gateway()
            created = bot.call(OWNER, "create_issue_wakeup", create_args())
            self.assertEqual(created["status"], "confirmed", created)
            revised = bot.call(OWNER, "update_issue_wakeup", rule_args(focus="delivery"))
            self.assertEqual(revised["status"], "confirmed", revised)
            args = rule_args(revision=revised["receipt"]["revision"])
            triggered = bot.call(OWNER, "trigger_issue_wakeup", args)
            self.assertEqual(triggered["status"], "unknown", triggered)
            self.assertTrue(upstream.trigger_pending)
            upstream.rules[0].update(last_task_id=RUN, fire_count=1, enabled=False)
            receipt = gateway().call(OWNER, "trigger_issue_wakeup", args)
        self.assertEqual(receipt["status"], "confirmed", receipt)
        self.assertEqual(receipt["receipt"]["last_run_id"], RUN)
        self.assertEqual([path for _, path, _, _ in writes(calls)],
                         [RULE_PATH, RULE + "/instruction", RULE + "/trigger"])


if __name__ == "__main__":
    unittest.main()
