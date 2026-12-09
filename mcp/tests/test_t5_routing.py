"""Exercise dynamic T5 admission through the normal HTTP MCP dispatcher."""

from concurrent.futures import ThreadPoolExecutor
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event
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
from test_audit_thread import READ, ROOT, ROOT_PATH, WRITE, row
from test_gateway_http import LoopbackOAuth, GatewayFixture, request
from test_native_operations import AGENT, AUTH, COMMENT, NOTE_PATH, OTHER, PROJECT, PROJECT_PATH, USER, WS, fixture, project_row, writes
from test_t5_reply_fence import reply, route


def uid(value):
    return str(UUID(int=value))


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

    def test_unenrolled_project_allows_only_the_pinned_pilot_worker_and_current_lead(self):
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
                                          t5_routing=T5Routing(self.root, pilots=[frozen])),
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
                    self.assertEqual(read, outside)
                    self.assertEqual(len(writes(calls)), 1)


if __name__ == "__main__":
    unittest.main()
