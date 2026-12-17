"""Exercise dynamic T5 admission through the normal HTTP MCP dispatcher."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import UUID

from starlette.testclient import TestClient

from multica_backend.action_journal import ActionJournal
from multica_backend.auth import AuthError, Caller
from multica_backend.gateway import Gateway, Instance, TOOL_CATALOG, Workspace
from multica_backend.server import build_app
from multica_backend.t5_reply_fence import T5ReplyFence
from multica_backend.t5_routing import T5Routing
from test_audit_thread import READ, REPLY, ROOT, ROOT_PATH, WRITE, row
from test_gateway_http import LoopbackOAuth, GatewayFixture, request
from test_native_operations import (
    AGENT, AUTH, COMMENT, ISSUE, ISSUE_PATH, NOTE_PATH, OTHER, PROJECT, PROJECT_PATH, USER, WS,
    fixture, issue_row, project_row, writes,
)
from test_t5_reply_fence import reply, route


def uid(value):
    return str(UUID(int=value))


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Callers(LoopbackOAuth):
    async def authenticate(self, authorization):
        if authorization in ("Bearer worker", "Bearer old", "Bearer outsider"):
            client = authorization.split()[1]
            principal = "github:9" if client == "outsider" else "github:42"
            return Caller(principal, frozenset({"read", "write"}), client)
        raise AuthError(401, "unauthenticated")


class Backend(GatewayFixture):
    def __init__(self, state_dir, binding):
        super().__init__()
        self.state_dir = state_dir
        self.binding = binding
        self.native_entered = Event()
        self.native_return = Event()
        self.pause = False

    def _scope(self, principal, instance_id, workspace_id):
        assert principal == "github:42"
        assert instance_id == self.binding["instance_id"]
        assert workspace_id == self.binding["workspace_id"]
        return (SimpleNamespace(enabled_writes={"reply_issue_thread"}),
                SimpleNamespace(audit_thread_projects={self.binding["project_id"]}))

    def call(self, principal, name, arguments, **kwargs):
        if name == "reply_issue_thread" and self.pause:
            self.native_entered.set()
            if not self.native_return.wait(timeout=4):
                raise TimeoutError("test did not release native call")
        return super().call(principal, name, arguments)


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("multica_backend.t5_routing._OWNER_UID", os.getuid()))
        self.lock = self.root / "routing.lock"
        self.lock.touch()
        self.lock.chmod(0o644)
        (self.root / "bindings").mkdir(mode=0o755)
        self.state = self.root / "state"
        self.state.mkdir()
        self.action = ActionJournal(self.state / "actions.sqlite3")
        with sqlite3.connect(self.state / "delivery.sqlite3") as db:
            db.execute("CREATE TABLE gateway_request_tools(principal TEXT, request_id TEXT, tool TEXT)")
        self.legacy = T5ReplyFence.parse(dict(**route(), principal="github:42", oauth_client_id="worker"))
        self.dynamic = dict(**route(), content="同范围冻结正文")
        self.dynamic.update(issue_id=uid(901), thread_id=uid(902), parent_id=uid(902), request_id=uid(903))
        fingerprint = ActionJournal.fingerprint("fixture", "reply_issue_thread", {k: v for k, v in self.dynamic.items()
                                                                                 if k not in {"request_id", "instance_id"}})
        self.binding = {k: v for k, v in self.dynamic.items() if k != "content"}
        self.binding.update(schema_version=2, job_id="t5-job-registry", payload_hash="a" * 64,
                            approval_id="t5-approved-on-card", mode="prepared", generation=1,
                            fingerprint=fingerprint, event_id="t5-original-result", action="2 首期跨项目",
                            version="2026.12", endpoint="result")
        self.install(self.binding)
        self.backend = Backend(self.state, self.binding)
        self.client = self.enterContext(TestClient(build_app(
            self.backend, TOOL_CATALOG, Callers(), t5_reply_fence=self.legacy, t5_routing=T5Routing(self.root)),
            base_url="https://multica.example.invalid"))

    def install(self, body):
        file = self.root / "bindings" / (sha256(body["job_id"].encode()).hexdigest() + ".json")
        stage = self.root / "stage.json"
        with self.lock.open("rb+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            stage.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
            stage.chmod(0o644)
            stage.replace(file)
        return file

    def mode(self, mode, generation):
        self.install({**self.binding, "mode": mode, "generation": generation})

    def receipt(self, caller="worker"):
        res = request(self.client, "tools/call", {"name": "get_t5_binding",
                                                "arguments": {"job_id": self.binding["job_id"]}}, bearer=caller)
        return res.json()["result"]["structuredContent"]

    def assertRejected(self, caller, args, reason="t5_reply_writer_rejected"):
        self.assertEqual(reply(self.client, caller, args), {"error": {"code": reason}})

    def test_wakeup_cannot_substitute_for_t5_or_use_the_worker_client(self):
        def create(caller, source):
            fields = {k: source[k] for k in ("instance_id", "workspace_id", "project_id", "issue_id", "parent_id")}
            args = dict(fields, request_id=uid(927), focus="handoff", plan=dict(kind="at", at="2027-01-01T00:00:00Z"))
            return request(self.client, "tools/call", {"name": "create_issue_wakeup", "arguments": args},
                           bearer=caller).json()["result"]["structuredContent"]

        rejected = {"error": {"code": "t5_reply_writer_rejected"}}
        self.assertEqual(create("old", self.dynamic), rejected)
        self.mode("managed", 2)
        self.assertEqual(create("old", self.dynamic), rejected)
        self.assertEqual(create("old", route()), rejected)
        free = dict(self.dynamic, parent_id=uid(928))
        self.assertEqual(create("worker", free), rejected)
        self.assertEqual(self.backend.calls, [])
        self.assertEqual(create("old", free)["action"], "create_issue_wakeup")

    def test_transitions_freeze_only_the_registered_scope_and_preserve_pilot(self):
        self.assertRejected("worker", self.dynamic)
        self.assertRejected("old", self.dynamic)
        self.assertRejected("outsider", self.dynamic)
        self.assertEqual(self.backend.calls, [])
        first = self.receipt()
        self.assertEqual(first["t5_binding"]["generation"], 1)
        self.assertEqual(first["unresolved"], {"scope": 0, "unattributed": 0})
        self.assertEqual(self.receipt("outsider"), {"error": {"code": "scope_unavailable"}})
        self.mode("managed", 2)
        self.assertRejected("old", self.dynamic)
        self.assertRejected("worker", {**self.dynamic, "content": "改变正文"})
        self.assertRejected("worker", {**self.dynamic, "request_id": uid(929)})
        self.assertEqual(len(self.backend.calls), 0)
        self.assertEqual(reply(self.client, "worker", self.dynamic)["action"], "reply_issue_thread")
        second = self.receipt()
        self.assertEqual(second["t5_binding"]["mode"], "managed")
        self.assertNotEqual(first["t5_binding"]["sha256"], second["t5_binding"]["sha256"])
        self.mode("drain", 3)
        self.assertRejected("worker", self.dynamic)
        self.assertRejected("old", self.dynamic)
        self.mode("returned", 4)
        self.assertRejected("worker", self.dynamic)
        self.assertRejected("old", {**self.dynamic, "request_id": uid(929)})
        self.assertEqual(reply(self.client, "old", self.dynamic)["action"], "reply_issue_thread")
        self.assertRejected("outsider", self.dynamic)
        legacy = dict(**route(), content="先前已经受管")
        self.assertRejected("old", legacy)
        self.assertEqual(reply(self.client, "worker", legacy)["action"], "reply_issue_thread")
        unrelated = {**self.dynamic, "parent_id": uid(950), "request_id": uid(951)}
        self.assertRejected("worker", unrelated)
        self.assertEqual(reply(self.client, "old", unrelated)["action"], "reply_issue_thread")

    def test_registered_request_id_stays_protected_when_parent_moves(self):
        for generation, mode in enumerate(("prepared", "managed", "drain", "returned"), start=1):
            self.mode(mode, generation)
            moved = {**self.dynamic, "parent_id": uid(950)}
            for caller in ("old", "worker"):
                with self.subTest(mode=mode, caller=caller):
                    self.assertRejected(caller, moved)
            self.assertEqual(self.backend.calls, [])

    def test_unresolved_route_and_legacy_claim_counted_before_any_effect(self):
        known, other, unscoped, docs = map(uid, (931, 932, 933, 934))
        moved = self.dynamic["request_id"]
        for key, tool in ((known, "reply_issue_thread"), (other, "reply_issue_thread"),
                          (unscoped, "reply_issue_thread"), (docs, "create_doc")):
            with sqlite3.connect(self.state / "delivery.sqlite3") as db:
                db.execute("INSERT INTO gateway_request_tools VALUES ('github:42', ?, ?)", (key, tool))
        self.action.claim("github:42", known, "1" * 64,
                          reply_scope=(self.dynamic["issue_id"], self.dynamic["parent_id"]))
        self.action.claim("github:42", other, "2" * 64, reply_scope=(uid(301), uid(302)))
        self.action.claim("github:42", unscoped, "3" * 64)
        self.action.claim("github:42", docs, "4" * 64)
        self.action.claim("github:42", moved, "5" * 64, reply_scope=(uid(401), uid(402)))
        self.assertEqual(self.receipt()["unresolved"], {"scope": 2, "unattributed": 1})
        self.mode("managed", 2)
        self.assertRejected("worker", self.dynamic, "t5_reply_pending_reconciliation")
        self.assertEqual(self.backend.calls, [])
        self.action.finish("github:42", known, "1" * 64, {"status": "confirmed"})
        self.action.finish("github:42", unscoped, "3" * 64, {"status": "confirmed"})
        self.action.finish("github:42", moved, "5" * 64, {"status": "rejected"})
        self.assertEqual(self.receipt()["unresolved"], {"scope": 0, "unattributed": 0})
        self.assertEqual(reply(self.client, "worker", self.dynamic)["action"], "reply_issue_thread")

    def test_native_call_holds_shared_lock_even_before_registration(self):
        old_target = {**self.dynamic, "issue_id": uid(981), "parent_id": uid(982), "request_id": uid(983)}
        self.backend.pause = True
        with ThreadPoolExecutor(1) as pool:
            result = pool.submit(reply, self.client, "old", old_target)
            try:
                self.assertTrue(self.backend.native_entered.wait(timeout=3))
                with self.lock.open("rb+") as lock:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                self.backend.native_return.set()
            self.assertEqual(result.result(timeout=3)["action"], "reply_issue_thread")
        with self.lock.open("rb+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_corrupt_binding_blocks_replies_and_preserves_unrelated_tools(self):
        path = self.install(self.binding)
        path.chmod(0o664)
        self.assertRejected("old", self.dynamic, "t5_routing_unavailable")
        self.assertRejected("worker", self.dynamic, "t5_routing_unavailable")
        self.assertEqual(self.receipt(), {"error": {"code": "t5_routing_unavailable"}})
        got = request(self.client, "tools/call", {"name": "list_instances", "arguments": {}}, bearer="worker")
        self.assertTrue(got.json()["result"]["structuredContent"]["t5_writer"])
        path.chmod(0o644)
        self.install({**self.binding, "job_id": "t5-duplicate"})
        self.assertRejected("old", self.dynamic, "t5_routing_unavailable")
        path.write_text('{"job_id":"first", "job_id":"second"}', encoding="utf-8")
        self.assertRejected("old", self.dynamic, "t5_routing_unavailable")

    def test_two_independent_pilots_in_one_project_do_not_unlock_other_routes(self):
        original = {key: value for key, value in self.binding.items()
                    if key not in ("schema_version","mode","generation","event_id","fingerprint")}
        second = dict(original, job_id="t5-second", parent_id=uid(709), thread_id=uid(709),
                      issue_id=uid(710), approval_id="other-request", request_id=uid(711), payload_hash="c"*64)
        self.assertEqual(len(T5Routing(self.root, pilots=[original,second]).pilots),2)
        for keys in (("parent_id","issue_id"),("job_id",),("approval_id",),("request_id",)):
            with self.assertRaises(ValueError):
                T5Routing(self.root, pilots=[original,{**second, **{key:original[key] for key in keys}}])

    def test_pilot_policy_reads_private_service_credential(self):
        credential_dir = self.root / "credentials"
        credential_dir.mkdir(mode=0o700)
        path = credential_dir / "pilot"
        policy = {key: value for key, value in self.binding.items()
                  if key not in ("schema_version", "mode", "generation", "event_id", "fingerprint")}
        path.write_text(json.dumps([policy]), encoding="utf-8")
        path.chmod(0o400)
        with patch.dict("os.environ", {"MULTICA_MCP_T5_ROUTING_DIR": str(self.root),
                                       "MULTICA_MCP_T5_REPLY_PILOTS": str(path),
                                       "CREDENTIALS_DIRECTORY": str(credential_dir)}):
            self.assertEqual(T5Routing.from_env().pilots, {policy["job_id"]: policy})
        with patch.dict("os.environ", {"MULTICA_MCP_T5_ROUTING_DIR": str(self.root),
                                       "MULTICA_MCP_T5_REPLY_PILOTS": str(path),
                                       "CREDENTIALS_DIRECTORY": str(self.root)}):
            with self.assertRaisesRegex(ValueError, "unprotected routing path"):
                T5Routing.from_env()

    def test_projection_requires_an_explicit_deployment_switch(self):
        with patch.dict("os.environ", {"MULTICA_MCP_T5_ROUTING_DIR": str(self.root)}, clear=True):
            self.assertFalse(T5Routing.from_env().dynamic_authority)
        with patch.dict("os.environ", {"MULTICA_MCP_T5_DYNAMIC_AUTHORITY": "true"}, clear=True):
            with self.assertRaisesRegex(ValueError, "requires a routing directory"):
                T5Routing.from_env()
        with patch.dict("os.environ", {"MULTICA_MCP_T5_ROUTING_DIR": str(self.root),
                                       "MULTICA_MCP_T5_DYNAMIC_AUTHORITY": "true"}, clear=True):
            self.assertTrue(T5Routing.from_env().dynamic_authority)

    def install_authority(self, projects, *, expires_at=None):
        path = self.root / "authority.json"
        stage = self.root / "authority-stage.json"
        with self.lock.open("rb+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            stage.write_text(canonical({"schema_version": 1, "projects": projects,
                                        "expires_at": int(time()) + 60 if expires_at is None else expires_at}))
            stage.chmod(0o644)
            stage.replace(path)
        return path

    @contextmanager
    def dynamic_standard(self, overrides=(), *, ordinary_scope=(), pilots=(), decision="approved", enable_dynamic=True):
        approval = "t5-standard-" + "3" * 64
        job = "t5-" + sha256(canonical([PROJECT, approval]).encode()).hexdigest()
        action = "business.approval-relay"
        envelope = canonical(dict(job_id=job, request_id=approval, action=action, version="v1",
                                  endpoint="accepted", scope="已冻结的明确业务范围"))
        base = "https://multica.example.invalid/fixture/issues"
        content = canonical(dict(project_id=PROJECT, request_id=approval, scope=envelope,
                                 issue_ref=f"{base}/{ISSUE}#comment-{ROOT}", decision=decision,
                                 approver_id=USER, attested_by="g8-private-approval", reply_ref="original"))
        if decision == "declined":
            content += "\n请示已拒绝，只反馈决定，不执行。"
        arguments = {"instance_id": "fixture", **WRITE, "content": content}
        fingerprint = ActionJournal.fingerprint("fixture", "reply_issue_thread", {
            key: value for key, value in arguments.items() if key not in {"instance_id", "request_id"}
        })
        binding = {key: value for key, value in arguments.items() if key != "content"}
        binding.update(schema_version=2, job_id=job, payload_hash="b" * 64, approval_id=approval,
                       mode="managed", generation=2, fingerprint=fingerprint, event_id="t5-standard-result",
                       action=action, version="v1", endpoint="accepted")
        policy = dict(project_id=PROJECT, workspace_id=WS, instance_id="fixture", recipient="cloud-dot",
                      approvers=[USER], issue_base_url=base, actions={action: {"endpoint": "accepted"}},
                      source="explicit")
        self.install(binding)
        self.install_authority({PROJECT: policy})
        native_routes = {
            ("GET", PROJECT_PATH): project_row(lead_type="agent", lead_id=AGENT),
            ("GET", PROJECT_PATH + "/members"): {"members": [{"project_id": PROJECT, "user_id": USER}], "total": 1},
            ("GET", ROOT_PATH): [row(ROOT, None, content=envelope)],
            ("POST", NOTE_PATH): lambda body: row(COMMENT, ROOT, content=body["content"]),
            **dict(overrides),
        }
        with fixture(native_routes) as (adapter, calls, native):
            gateway = Gateway({
                "fixture": Instance("http://127.0.0.1:1", USER, AUTH, True, frozenset({"github:42"}),
                                    {WS: Workspace(AGENT, None, None, audit_thread_projects=frozenset(ordinary_scope))},
                                    frozenset({"reply_issue_thread"})),
            }, self.state)
            with patch.object(gateway, "_operations", return_value=adapter(state_path=self.state / "actions.sqlite3")):
                with TestClient(build_app(gateway, TOOL_CATALOG, Callers(), t5_reply_fence=self.legacy,
                                          t5_routing=T5Routing(self.root, dynamic_authority=enable_dynamic, pilots=pilots)),
                                base_url="https://multica.example.invalid") as client:
                    yield client, gateway, native, calls, binding, arguments, policy

    @staticmethod
    def binding_receipt(client, job_id, caller="worker"):
        result = request(client, "tools/call", {"name": "get_t5_binding", "arguments": {"job_id": job_id}},
                         bearer=caller)
        return result.json()["result"]["structuredContent"]

    @staticmethod
    def delegated_policy(binding, policy, **changes):
        return {**policy, "source": "workspace", "delegation_id": "cloud-work-v1",
                "eligible_after": "2026-11-01T00:00:00Z", "active_jobs": [binding["job_id"]],
                "relay_enabled": True, "report_enabled": True, **changes}

    def test_delegated_binding_hides_private_native_scope_and_blocks_cross_workspace_routes(self):
        with self.dynamic_standard() as (client, gateway, native, calls, binding, arguments, policy):
            self.install_authority({PROJECT: self.delegated_policy(binding, policy)})
            scope_unavailable = {"error": {"code": "scope_unavailable"}}
            wrong_route = {"error": {"code": "t5_reply_writer_rejected"}}
            unknown = self.binding_receipt(client, "t5-not-registered")
            self.assertEqual(unknown, scope_unavailable)
            self.assertEqual(self.binding_receipt(client, binding["job_id"], "outsider"), unknown)
            self.assertEqual(reply(client, "outsider", arguments), unknown)
            for change in ({"parent_id": REPLY}, {"project_id": OTHER}, {"instance_id": "other"},
                           {"workspace_id": OTHER}):
                with self.subTest(change=change):
                    self.assertEqual(reply(client, "worker", {**arguments, **change}), wrong_route)
            instance = gateway.instances["fixture"]
            gateway.instances["fixture"] = replace(instance, workspaces={OTHER: Workspace(AGENT, None, None)})
            self.assertEqual(self.binding_receipt(client, binding["job_id"]), unknown)
            self.assertEqual(reply(client, "worker", arguments), unknown)
            gateway.instances["fixture"] = instance
            private = project_row(lead_type="agent", lead_id=AGENT, visibility="private")
            for path in (PROJECT_PATH, ISSUE_PATH, "/api/me"):
                original = native["GET", path]
                try:
                    native["GET", PROJECT_PATH] = private
                    native["GET", path] = (404, {"error": "private details"})
                    self.assertEqual(self.binding_receipt(client, binding["job_id"]), unknown)
                    self.assertEqual(reply(client, "worker", arguments), unknown)
                finally:
                    native["GET", path] = original
            self.assertFalse(writes(calls))
            native["GET", PROJECT_PATH] = private
            members = PROJECT_PATH + "/members"
            original = native["GET", members]
            native["GET", members] = {"members": [{"project_id": PROJECT, "user_id": OTHER}], "total": 1}
            self.assertEqual(self.binding_receipt(client, binding["job_id"]), unknown)
            self.assertEqual(reply(client, "worker", arguments), unknown)
            native["GET", members] = {**original, "total": 2}
            self.assertEqual(self.binding_receipt(client, binding["job_id"]), unknown)
            self.assertEqual(reply(client, "worker", arguments), unknown)
            self.assertFalse(writes(calls))
            native["GET", members] = original
            self.assertEqual(self.binding_receipt(client, binding["job_id"])["t5_binding"]["job_id"],
                             binding["job_id"])
            self.assertEqual(reply(client, "worker", arguments)["receipt"]["comment_id"], COMMENT)
            self.assertEqual(len(writes(calls)), 1)

    def test_delegated_jobs_and_relay_report_permissions_are_required_separately(self):
        with self.dynamic_standard() as (client, gateway, _, calls, binding, arguments, policy):
            scope_unavailable = {"error": {"code": "scope_unavailable"}}
            get = lambda job=binding["job_id"]: self.binding_receipt(client, job)
            second = dict(binding, approval_id="t5-standard-" + "6" * 64, request_id=uid(674),
                          parent_id=REPLY, event_id="t5-second-job-result")
            second["job_id"] = "t5-" + sha256(canonical([PROJECT, second["approval_id"]]).encode()).hexdigest()
            self.install(second)
            delegated = self.delegated_policy(binding, policy)
            for changed in ({**delegated, "active_jobs": []}, {**delegated, "active_jobs": [second["job_id"]]},
                            {**delegated, "active_jobs": binding["job_id"]},
                            {**delegated, "delegation_id": ""},
                            {**delegated, "eligible_after": "2026-11-01T00:00:00"},
                            {**delegated, "eligible_after": "9999-12-01T00:00:00Z"},
                            {**delegated, "relay_enabled": 1},
                            {**delegated, "relay_enabled": False, "report_enabled": False},
                            dict((key, value) for key, value in delegated.items() if key != "report_enabled")):
                with self.subTest(changed=changed):
                    self.install_authority({PROJECT: changed})
                    self.assertEqual(get(), scope_unavailable)
                    self.assertEqual(reply(client, "worker", arguments), scope_unavailable)
            both = [binding["job_id"], second["job_id"]]
            self.install_authority({PROJECT: dict(delegated, active_jobs=both, relay_enabled=False)})
            self.assertEqual(get()["t5_binding"]["mode"], "managed")
            self.assertEqual(get(second["job_id"])["t5_binding"]["mode"], "managed")
            self.assertEqual(reply(client, "worker", arguments), scope_unavailable)
            instance = gateway.instances["fixture"]
            gateway.instances["fixture"] = replace(instance, enabled_writes=frozenset())
            self.assertEqual(get()["t5_binding"]["mode"], "managed")
            gateway.instances["fixture"] = instance
            self.assertFalse(writes(calls))
            self.install_authority({PROJECT: dict(delegated, active_jobs=both, report_enabled=False)})
            self.assertEqual(get(second["job_id"])["t5_binding"]["mode"], "managed")
            self.install(dict(binding, mode="returned", generation=4))
            self.assertEqual(reply(client, "old", arguments), scope_unavailable)
            self.assertFalse(writes(calls))
            self.install(binding)
            self.assertEqual(reply(client, "worker", arguments)["status"], "confirmed")
            self.assertEqual(len(writes(calls)), 1)

    def test_old_pilot_remains_drain_when_new_standard_in_same_project_becomes_eligible(self):
        pilot_route = dict(route(), project_id=PROJECT, workspace_id=WS, target_id=AGENT,
                           issue_id=uid(841), thread_id=uid(842), parent_id=uid(842), request_id=uid(843))
        pilot = dict(pilot_route, job_id="t5-historical-pilot", payload_hash="5" * 64, approval_id="old-pilot",
                     action="t5-receipt-check", version="v1", endpoint="accepted")
        pilot_args = dict(pilot_route, content="Old pilot content")
        self.install(dict(pilot, schema_version=2, mode="drain", generation=3, event_id="t5-pilot-historical",
                          fingerprint=ActionJournal.fingerprint("fixture", "reply_issue_thread", {
                              key: value for key, value in pilot_args.items() if key not in {"instance_id", "request_id"}
                          })))
        with self.dynamic_standard(pilots=[pilot]) as (client, _, _, calls, binding, arguments, policy):
            unavailable = {"error": {"code": "scope_unavailable"}}
            rejected = {"error": {"code": "t5_reply_writer_rejected"}}
            self.install_authority({})
            before = self.binding_receipt(client, pilot["job_id"])
            self.assertEqual(before["t5_binding"]["mode"], "drain")
            self.assertEqual(reply(client, "worker", arguments), unavailable)
            self.assertEqual(reply(client, "worker", pilot_args), rejected)
            self.install_authority({PROJECT: self.delegated_policy(binding, policy)})
            self.assertEqual(reply(client, "worker", arguments)["status"], "confirmed")
            self.assertEqual(self.binding_receipt(client, pilot["job_id"]), before)
            self.assertEqual(reply(client, "worker", pilot_args), rejected)
            self.assertEqual(len(writes(calls)), 1)

    def test_delegated_parent_boundary_and_withdrawal_zero_new_native_posts(self):
        with self.dynamic_standard(decision="declined") as (client, _, native, calls, binding, arguments, policy):
            parent = native["GET", ROOT_PATH][0]
            delegated = self.delegated_policy(binding, policy)
            for point in (parent["created_at"], "2026-12-02T00:00:00Z"):
                self.install_authority({PROJECT: dict(delegated, eligible_after=point)})
                self.assertEqual(reply(client, "worker", arguments),
                                 {"error": {"code": "standard_origin_changed"}})
            self.install_authority({PROJECT: delegated})
            current = self.binding_receipt(client, binding["job_id"])
            self.assertEqual(current["t5_binding"]["mode"], "managed")
            self.install_authority({PROJECT: dict(delegated, relay_enabled=False)})
            self.assertEqual(self.binding_receipt(client, binding["job_id"]), current)
            self.assertEqual(reply(client, "worker", arguments), {"error": {"code": "scope_unavailable"}})
            self.assertFalse(writes(calls))
            self.install_authority({PROJECT: delegated})
            self.assertEqual(reply(client, "worker", arguments)["status"], "confirmed")
            self.assertEqual(len(writes(calls)), 1)
            self.assertIn('"decision":"declined"', writes(calls)[0][3]["content"])
            self.assertIn("只反馈决定，不执行", writes(calls)[0][3]["content"])

    def test_delegated_withdrawn_evidence_cannot_claim_even_if_job_is_projected(self):
        with self.dynamic_standard(decision="withdrawn") as (client, _, _, calls, binding, arguments, policy):
            self.install_authority({PROJECT: self.delegated_policy(binding, policy)})
            self.assertEqual(reply(client, "worker", arguments),
                             {"error": {"code": "standard_origin_changed"}})
            self.assertFalse(writes(calls))

    def test_private_membership_is_reread_after_gateway_preflight_before_native_claim(self):
        with self.dynamic_standard() as (client, _, native, calls, binding, arguments, policy):
            self.install_authority({PROJECT: self.delegated_policy(binding, policy)})
            native["GET", PROJECT_PATH] = project_row(lead_type="agent", lead_id=AGENT, visibility="private")
            path = PROJECT_PATH + "/members"
            original = native["GET", path]
            reads = []

            def lost_access(_):
                reads.append(path)
                return original if len(reads) == 1 else {"members": [], "total": 0}

            native["GET", path] = lost_access
            self.assertEqual(reply(client, "worker", arguments),
                             {"error": {"code": "scope_unavailable"}})
            self.assertEqual(reads, [path, path])
            self.assertFalse(writes(calls))
            native["GET", path] = original
            self.assertEqual(self.binding_receipt(client, binding["job_id"])["unresolved"],
                             {"scope": 0, "unattributed": 0})

    def test_workspace_projection_does_not_change_compatibility_entrypoints_when_disabled(self):
        with self.dynamic_standard(enable_dynamic=False) as (client, _, _, calls, binding, arguments, policy):
            self.install_authority({PROJECT: self.delegated_policy(binding, policy)})
            denied = {"error": {"code": "scope_unavailable"}}
            self.assertEqual(self.binding_receipt(client, binding["job_id"]), denied)
            self.assertEqual(reply(client, "worker", arguments), denied)
            self.assertFalse(writes(calls))

    def test_delegated_native_lead_changes_block_new_claims_and_preserve_an_old_receipt(self):
        with self.dynamic_standard() as (client, _, native, calls, binding, arguments, policy):
            self.install_authority({PROJECT: self.delegated_policy(binding, policy)})
            for changed in (project_row(lead_id=OTHER, lead_type="agent"), project_row(lead_id=None, lead_type=None)):
                native["GET", PROJECT_PATH] = changed
                self.assertEqual(reply(client, "worker", arguments),
                                 {"error": {"code": "project_lead_changed"}})
            self.assertFalse(writes(calls))
            native["GET", PROJECT_PATH] = project_row(lead_id=AGENT, lead_type="agent")
            original = reply(client, "worker", arguments)
            self.assertEqual(original["status"], "confirmed")
            native["GET", PROJECT_PATH] = project_row(lead_id=OTHER, lead_type="agent")
            self.assertEqual(reply(client, "worker", arguments), original)
            self.assertEqual(len(writes(calls)), 1)

    def test_dynamic_grant_admits_only_exact_bound_route_without_expanding_generic_permissions(self):
        with self.dynamic_standard() as (client, gateway, _, calls, binding, arguments, policy):
            denied = {"error": {"code": "scope_unavailable"}}
            rejected = {"error": {"code": "t5_reply_writer_rejected"}}
            get = lambda caller="worker": self.binding_receipt(client, binding["job_id"], caller)
            self.assertEqual(get()["t5_binding"]["generation"], 2)
            self.assertEqual(get("old"), get())
            self.assertEqual(get("outsider"), denied)
            self.assertEqual(reply(client, "old", arguments), rejected)
            self.assertEqual(reply(client, "worker", {**arguments, "project_id": OTHER}), rejected)
            self.assertEqual(reply(client, "old", {**arguments, "parent_id": OTHER}), rejected)
            ordinary = {**arguments, "parent_id": OTHER, "thread_id": OTHER, "request_id": uid(400)}
            self.assertEqual(reply(client, "worker", ordinary), rejected)
            self.assertEqual(reply(client, "old", ordinary), denied)
            read = request(client, "tools/call", {"name": "read_issue_thread",
                           "arguments": {"instance_id": "fixture", **READ}}, bearer="worker")
            self.assertTrue(read.json()["result"]["structuredContent"]["complete"])
            instance = gateway.instances["fixture"]
            gateway.instances["fixture"] = replace(instance, enabled_writes=frozenset())
            self.assertEqual(get(), denied)
            self.assertEqual(reply(client, "worker", arguments), {"error": {"code": "write_capability_disabled"}})
            self.assertFalse(writes(calls))
            gateway.instances["fixture"] = instance
            self.install_authority({PROJECT: {**policy, "source": "workspace", "display_title": "renamed"}})
            first = reply(client, "worker", arguments)
            self.assertEqual(first["receipt"]["comment_id"], COMMENT)
            self.assertEqual(reply(client, "worker", arguments), first)
            self.assertEqual(len(writes(calls)), 1)

    def test_authority_missing_expired_or_revoked_cannot_fall_back_to_static_project(self):
        with self.dynamic_standard(ordinary_scope=[PROJECT]) as (client, _, _, calls, binding, arguments, policy):
            denied = {"error": {"code": "scope_unavailable"}}
            unavailable = {"error": {"code": "t5_routing_unavailable"}}
            get = lambda: self.binding_receipt(client, binding["job_id"])
            self.assertEqual(get()["t5_binding"]["mode"], "managed")
            for projects in ({}, {OTHER: dict(policy, project_id=OTHER)},
                             {PROJECT: dict(policy, workspace_id=OTHER)},
                             {PROJECT: dict(policy, actions={})}, {PROJECT: dict(policy, recipient="other")}):
                with self.subTest(projects=projects):
                    self.install_authority(projects)
                    self.assertEqual(get(), denied)
                    self.assertEqual(reply(client, "worker", arguments), denied)
            path = self.install_authority({PROJECT: policy}, expires_at=int(time()) - 1)
            self.assertEqual(get(), unavailable)
            self.assertEqual(reply(client, "worker", arguments), unavailable)
            path.unlink()
            self.assertEqual(get(), unavailable)
            self.assertEqual(reply(client, "worker", arguments), unavailable)
            path = self.install_authority({PROJECT: policy})
            path.chmod(0o664)
            self.assertEqual(get(), unavailable)
            self.assertEqual(reply(client, "worker", arguments), unavailable)
            self.assertFalse(writes(calls))

    def test_standard_claim_reads_live_card_and_original_authority(self):
        with self.dynamic_standard() as (client, _, native, calls, binding, arguments, policy):
            parent = native["GET", ROOT_PATH][0]
            cases = (
                (PROJECT_PATH, project_row(lead_type="agent", lead_id=OTHER), "project_lead_changed"),
                (PROJECT_PATH, project_row(lead_type="agent", lead_id=AGENT, archived_at="present"), "project_archived"),
                (ISSUE_PATH, issue_row(status="done"), "inactive_issue"),
                (ISSUE_PATH, issue_row(project_id=OTHER), "scope_mismatch"),
                (ROOT_PATH, [dict(parent, content="changed")], "standard_origin_changed"),
                (ROOT_PATH, [dict(parent, content=parent["content"] + '\n{"action":"business.approval-relay"}')],
                 "standard_origin_changed"),
                (ROOT_PATH, [dict(parent, author_id=OTHER)], "standard_origin_changed"),
                (ROOT_PATH, [dict(parent, deleted_at=parent["created_at"])], "thread_root_unconfirmed"),
            )
            for path, value, error in cases:
                with self.subTest(error=error):
                    original = native["GET", path]
                    try:
                        native["GET", path] = value
                        response = reply(client, "worker", arguments)
                    finally:
                        native["GET", path] = original
                    self.assertEqual(response, {"error": {"code": error}})
            self.install_authority({PROJECT: dict(policy, approvers=[OTHER])})
            self.assertEqual(reply(client, "worker", arguments),
                             {"error": {"code": "standard_origin_changed"}})
            self.assertEqual(self.binding_receipt(client, binding["job_id"])["unresolved"],
                             {"scope": 0, "unattributed": 0})
            self.assertFalse(writes(calls))

    def test_expiry_during_native_preflight_blocks_the_write_claim(self):
        with self.dynamic_standard() as (client, _, native, calls, binding, arguments, _):
            moment = int(time())
            actual = native["GET", ROOT_PATH]

            def read_parent(_):
                clock.return_value = moment + 61
                return actual

            native["GET", ROOT_PATH] = read_parent
            with patch("multica_backend.t5_routing.time", return_value=moment) as clock:
                self.assertEqual(reply(client, "worker", arguments), {"error": {"code": "t5_authority_expired"}})
            self.assertFalse(writes(calls))
            self.assertEqual(self.binding_receipt(client, binding["job_id"])["unresolved"],
                             {"scope": 0, "unattributed": 0})

    def test_revocation_and_prepared_or_claimed_action_share_the_route_lock(self):
        entered = Event()
        release = Event()

        def disconnect(_body):
            entered.set()
            if not release.wait(timeout=4):
                raise TimeoutError("test did not release native call")
            return None

        with self.dynamic_standard({("POST", NOTE_PATH): disconnect}) as (
                client, _, _, calls, binding, arguments, policy):
            delegated = self.delegated_policy(binding, policy)
            self.install_authority({PROJECT: delegated})
            rejected = {"error": {"code": "t5_reply_writer_rejected"}}
            self.install(dict(binding, mode="prepared", generation=1))
            self.assertEqual(reply(client, "worker", arguments), rejected)
            self.assertEqual(reply(client, "old", arguments), rejected)
            self.assertFalse(writes(calls))
            self.install(binding)
            self.assertEqual(self.binding_receipt(client, binding["job_id"])["t5_binding"]["mode"], "managed")
            self.install_authority({})
            self.assertEqual(reply(client, "worker", arguments), {"error": {"code": "scope_unavailable"}})
            self.assertFalse(writes(calls))
            self.install_authority({PROJECT: delegated})
            with ThreadPoolExecutor(1) as pool:
                pending = pool.submit(reply, client, "worker", arguments)
                try:
                    self.assertTrue(entered.wait(timeout=3))
                    with self.lock.open("rb+") as lock:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    release.set()
                self.assertEqual(pending.result(timeout=3)["status"], "unknown")
            self.assertEqual(self.binding_receipt(client, binding["job_id"])["unresolved"],
                             {"scope": 1, "unattributed": 0})
            self.assertEqual(reply(client, "worker", arguments),
                             {"error": {"code": "t5_reply_pending_reconciliation"}})
            self.install_authority({})
            self.assertEqual(reply(client, "worker", arguments), {"error": {"code": "scope_unavailable"}})
            self.assertEqual(len(writes(calls)), 1)

    def test_enrolled_standard_route_rechecks_native_lead_before_its_first_post(self):
        arguments = {"instance_id": "fixture", **WRITE}
        frozen = {key: value for key, value in arguments.items() if key != "content"}
        fingerprint = ActionJournal.fingerprint("fixture", "reply_issue_thread", {
            key: value for key, value in arguments.items() if key not in {"instance_id", "request_id"}
        })
        record = dict(frozen, job_id="t5-standard", payload_hash="b" * 64,
                      approval_id="t5-standard-original", schema_version=2, generation=2, mode="managed",
                      fingerprint=fingerprint, event_id="t5-standard-event", action="复核", version="v2",
                      endpoint="accepted")
        self.install(record)
        routes = {
            ("GET", PROJECT_PATH): project_row(lead_type="agent", lead_id=OTHER),
            ("GET", ROOT_PATH): [row(ROOT, None)],
            ("POST", NOTE_PATH): lambda body: row(COMMENT, ROOT, content=body["content"]),
        }
        with fixture(routes) as (adapter, calls, native):
            gateway = Gateway({
                "fixture": Instance("http://127.0.0.1:1", USER, AUTH, True, frozenset({"github:42"}),
                                    {WS: Workspace(AGENT, None, None)}, frozenset({"reply_issue_thread"})),
            }, self.state)
            with patch.object(gateway, "_operations", return_value=adapter(state_path=self.state / "actions.sqlite3")):
                with TestClient(build_app(gateway, TOOL_CATALOG, Callers(), t5_reply_fence=self.legacy,
                                          t5_routing=T5Routing(self.root)),
                                base_url="https://multica.example.invalid") as client:
                    rejected = {"error": {"code": "t5_reply_writer_rejected"}}
                    self.assertEqual(reply(client, "old", arguments), rejected)
                    self.assertEqual(reply(client, "worker", arguments), {"error": {"code": "scope_unavailable"}})
                    gateway.instances["fixture"].workspaces[WS] = Workspace(
                        AGENT, None, None, audit_thread_projects=frozenset({PROJECT})
                    )
                    self.assertEqual(reply(client, "worker", arguments),
                                     {"error": {"code": "project_lead_changed"}})
                    self.assertEqual(writes(calls), [])
                    native["GET", PROJECT_PATH] = project_row(lead_type="agent", lead_id=AGENT)
                    self.assertEqual(reply(client, "worker", arguments)["receipt"]["comment_id"], COMMENT)
                    self.assertEqual(reply(client, "worker", arguments)["receipt"]["comment_id"], COMMENT)
                    self.assertEqual(len(writes(calls)), 1)

    def test_unenrolled_project_limits_replies_to_the_pinned_pilot_worker_and_current_lead(self):
        args = {"instance_id": "fixture", **WRITE}
        frozen = {key: value for key, value in args.items() if key != "content"}
        frozen.update(job_id="t5-pilot", payload_hash="b" * 64, approval_id="t5-pilot-original",
                      action="t5-receipt-check", version="v1", endpoint="accepted")
        fingerprint = ActionJournal.fingerprint("fixture", "reply_issue_thread", {
            key: value for key, value in args.items() if key not in {"instance_id", "request_id"}
        })
        record = dict(frozen, schema_version=2, generation=1, mode="prepared", fingerprint=fingerprint,
                      event_id="t5-pilot-event")
        routes = {
            ("GET", PROJECT_PATH): project_row(lead_type="agent", lead_id=AGENT),
            ("GET", ROOT_PATH): [row(ROOT, None)],
            ("POST", NOTE_PATH): lambda body: row(COMMENT, ROOT, content=body["content"]),
        }
        with fixture(routes) as (adapter, calls, native):
            gateway = Gateway({
                "fixture": Instance("http://127.0.0.1:1", USER, AUTH, True, frozenset({"github:42"}),
                                    {WS: Workspace(AGENT, None, None)}, frozenset({"reply_issue_thread"})),
            }, self.state)
            with patch.object(gateway, "_operations", return_value=adapter(state_path=self.state / "actions.sqlite3")):
                with TestClient(build_app(gateway, TOOL_CATALOG, Callers(), t5_reply_fence=self.legacy,
                                          t5_routing=T5Routing(self.root, pilots=[frozen], dynamic_authority=True)),
                                base_url="https://multica.example.invalid") as client:
                    rejected = {"error": {"code": "t5_reply_writer_rejected"}}
                    outside = {"error": {"code": "scope_unavailable"}}
                    self.assertFalse(gateway.instances["fixture"].workspaces[WS].audit_thread_projects)
                    self.assertEqual(reply(client, "old", args), outside)
                    self.assertEqual(reply(client, "worker", args), rejected)
                    self.install(record)
                    received = request(client, "tools/call", {"name": "get_t5_binding",
                                       "arguments": {"job_id": frozen["job_id"]}},
                                       bearer="worker").json()["result"]["structuredContent"]
                    self.assertEqual(received["t5_binding"]["mode"], "prepared")
                    self.assertEqual(reply(client, "worker", args), rejected)
                    self.install({**record, "mode": "managed", "generation": 2, "payload_hash": "c" * 64})
                    self.assertEqual(reply(client, "worker", args), outside)
                    self.install({**record, "mode": "managed", "generation": 2})
                    self.assertEqual(reply(client, "worker", {**args, "content": "changed"}), rejected)
                    self.assertEqual(reply(client, "old", args), rejected)
                    self.assertEqual(reply(client, "old", {**args, "parent_id": OTHER}), rejected)
                    native["GET", PROJECT_PATH] = project_row(lead_type="agent", lead_id=OTHER)
                    self.assertEqual(reply(client, "worker", args), {"error": {"code": "project_lead_changed"}})
                    self.assertEqual(writes(calls), [])
                    native["GET", PROJECT_PATH] = routes["GET", PROJECT_PATH]
                    success = reply(client, "worker", args)
                    self.assertEqual(success["receipt"]["comment_id"], COMMENT)
                    self.assertEqual(len(writes(calls)), 1)
                    self.install({**record, "mode": "returned", "generation": 4})
                    self.assertEqual(reply(client, "old", args), rejected)
                    self.assertEqual(reply(client, "worker", args), rejected)
                    read = request(client, "tools/call", {"name": "read_issue_thread",
                                   "arguments": {"instance_id": "fixture", **READ}},
                                   bearer="worker").json()["result"]["structuredContent"]
                    self.assertTrue(read["complete"])
                    self.assertEqual(len(writes(calls)), 1)


if __name__ == "__main__":
    unittest.main()
