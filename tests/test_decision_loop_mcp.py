import asyncio
from importlib.util import find_spec
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import unittest

from decision_loop.checkpoint import Checkpoint
from decision_loop.decision import DecisionServiceError, decide, query_feedback
from decision_loop.mcp_decision import DecisionServiceMCP


class MCPConfigurationTest(unittest.TestCase):
    def test_pins_a_plain_endpoint_without_url_credentials(self):
        for url in (
            "http://decision.example.test/mcp",
            "https://fixture@example.test/mcp",
            "https://decision.example.test/mcp?bearer=fixture",
            "https://decision.example.test/mcp#fragment",
            "https://decision.example.test:fixture/mcp",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "invalid Decision Service MCP URL"):
                DecisionServiceMCP(url, "synthetic", caller_scope="role")
        with self.assertRaisesRegex(ValueError, "role and bearer required"):
            DecisionServiceMCP("https://decision.example.test/mcp", "synthetic\nrole", caller_scope="role")

    def test_rejects_unsupported_tool_and_unbound_lookup(self):
        service = DecisionServiceMCP("https://decision.example.test/mcp", "synthetic", caller_scope="role")
        with self.assertRaisesRegex(ValueError, "unknown Decision Service feedback tool"):
            service.call("tools/list", {})
        with self.assertRaisesRegex(ValueError, "one Decision Service identifier"):
            service.get_decision(request_id="one", decision_id="two")


@unittest.skipUnless(find_spec("decision_service") and find_spec("httpx2"),
                     "requires the Decision Service venv for isolated /mcp tests")
class MCPServiceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from starlette.responses import RedirectResponse
        import uvicorn

        from decision_service.app import create_app
        from decision_service.settings import Settings

        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.path = Path(directory.name)
        cls.calls = []
        cls.evaluations = []
        settings = Settings(
            db_path=cls.path / "service.sqlite3",
            callers={
                "test-role-token": {"caller_scope": "role-one", "project_ids": ["p"], "bank_ids": ["p-bank"]},
                "test-other-role": {"caller_scope": "role-two", "project_ids": ["p"], "bank_ids": []},
            },
            default_banks={"p": ["p-bank"]},
            service_bank_ids=["p-bank"],
        )

        def decide_provider(body, _, __):
            cls.evaluations.append(body)
            return {"status": "ok", "answer": {"type": "choice", "choice": "a"}, "model": {}}

        def retrieve(body, banks, options):
            return {"evidence": [], "banks": [
                {"bank_id": bank, "status": "empty", "reason_code": None} for bank in banks
            ]}

        app = create_app(settings, retrieve=retrieve, decide=decide_provider)

        @app.middleware("http")
        async def observe(request, next_handler):
            cls.calls.append((request.method, request.url.path, request.headers.get("authorization")))
            return await next_handler(request)

        sock = socket.socket()
        cls.addClassCleanup(sock.close)
        sock.bind(("127.0.0.1", 0))
        socket_port = sock.getsockname()[1]
        cls.base_url = f"http://127.0.0.1:{socket_port}"

        @app.post("/same-origin")
        async def same_origin():
            return RedirectResponse("/mcp", status_code=307)

        @app.post("/different-origin")
        async def different_origin():
            return RedirectResponse(f"http://localhost:{socket_port}/mcp", status_code=307)

        @app.post("/delayed")
        async def delayed():
            await asyncio.sleep(0.25)
            return {}

        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()

        def stop():
            server.should_exit = True
            thread.join(5)

        cls.addClassCleanup(stop)
        deadline = monotonic() + 5
        while not server.started and thread.is_alive() and monotonic() < deadline:
            sleep(0.01)
        if not server.started:
            raise RuntimeError("isolated MCP server failed to start")

    def client(self, path="/mcp", token="test-role-token", caller_scope="role-one"):
        return DecisionServiceMCP(self.base_url + path, token, caller_scope=caller_scope, timeout=4)

    def test_native_selection_readback_feedback_and_input_conflict(self):
        with TemporaryDirectory() as directory:
            checkpoint = Checkpoint(Path(directory) / "checkpoint.sqlite3", workspace_id="workspace",
                                    project_id="p", issue_id="issue", checkpoint_id="unit",
                                    caller_scope="role-one")
            service = self.client()
            question = {
                "question_key": "verification-order", "question": "先核哪项？", "context": {},
                "choices": [
                    {"candidate_id": "a", "description": "A", "parameters": {"limit": 1}},
                    {"candidate_id": "b", "description": "B", "parameters": {"limit": 2}},
                ],
            }
            evaluations_before = len(self.evaluations)
            decision = decide(checkpoint, service, question)
            self.assertEqual((decision["status"], decision["candidate_id"]), ("suggested", "a"))
            self.assertEqual(decision["record"]["retrieval"]["banks"],
                             [{"bank_id": "p-bank", "status": "empty", "reason_code": None}])
            replay = decide(checkpoint, service, question)
            self.assertEqual(replay["decision_id"], decision["decision_id"])
            self.assertEqual(len(self.evaluations), evaluations_before + 1)
            sent = service.call("record_decision_feedback", {
                "schema_version": 1, "project_id": "p", "event_id": "fixture-correction", "revision": 1,
                "kind": "correction", "decision_ids": [decision["decision_id"]],
                "subject_ref": decision["record"]["subject_ref"],
                "observed_at": "2026-11-30T10:00:00+08:00",
                "payload": {"target_ref": "fixture-reference", "text": "verified",
                            "reason_codes": [], "evidence_refs": []},
            })
            self.assertTrue(sent["received"])
            lookup = query_feedback(checkpoint, service, decision_id=decision["decision_id"])
            self.assertEqual(lookup["feedback"][0]["receipt_id"], sent["receipt_id"])
            conflict = {**self.evaluations[-1], "question": "Changed"}
            with self.assertRaisesRegex(DecisionServiceError, "input_conflict"):
                service.evaluate(conflict)
            other = self.client(token="test-other-role", caller_scope="role-two")
            with self.assertRaisesRegex(DecisionServiceError, "not_found"):
                other.get_decision(request_id=decision["request_id"])

    def test_only_tool_not_found_confirms_an_absent_decision(self):
        good = self.client()
        with self.assertRaises(DecisionServiceError) as missing:
            good.get_decision(request_id="missing")
        self.assertEqual((missing.exception.code, missing.exception.http_status), ("not_found", None))
        self.assertEqual(good.call("get_decision", {"request_id": "missing"}),
                         {"error": {"code": "not_found"}})

        wrong_path = self.client("/missing-route")
        with self.assertRaises(DecisionServiceError) as absent_route:
            wrong_path.get_decision(request_id="missing")
        self.assertEqual((absent_route.exception.code, absent_route.exception.http_status), ("http_error", 404))
        with self.assertRaisesRegex(OSError, "http_error"):
            wrong_path.call("get_decision", {"request_id": "missing"})

    def test_authentication_failure_does_not_fall_back_to_oauth(self):
        start = len(self.calls)
        with self.assertRaises(DecisionServiceError) as denied:
            self.client(token="invalid-role-token").get_decision(request_id="missing")
        self.assertEqual((denied.exception.code, denied.exception.http_status), ("unauthenticated", 401))
        self.assertFalse(denied.exception.request_rejected)
        self.assertEqual(self.calls[start:], [("POST", "/mcp", "Bearer invalid-role-token")])

    def test_structured_project_denial_confirms_request_was_rejected(self):
        with self.assertRaisesRegex(DecisionServiceError, "forbidden_scope") as denied:
            self.client().evaluate({"kind": "predicate", "schema_version": 1,
                                    "question": "A bounded question?", "context": {},
                                    "project_id": "another-project"})
        self.assertTrue(denied.exception.request_rejected)

    def test_never_follows_either_kind_of_redirect(self):
        for path in ("/same-origin", "/different-origin"):
            with self.subTest(path=path):
                start = len(self.calls)
                with self.assertRaises(DecisionServiceError) as redirected:
                    self.client(path).get_decision(request_id="missing")
                self.assertEqual((redirected.exception.code, redirected.exception.http_status), ("http_error", 307))
                self.assertEqual(self.calls[start:], [("POST", path, "Bearer test-role-token")])

    def test_transport_deadline_remains_unknown(self):
        service = DecisionServiceMCP(self.base_url + "/delayed", "test-role-token",
                                     caller_scope="role-one", timeout=0.1)
        with self.assertRaisesRegex(DecisionServiceError, "timeout"):
            service.get_decision(request_id="missing")
