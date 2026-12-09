"""Exercise the reusable child and original MCP client over isolated HTTP."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "deployment/t5-handoff"
spec = importlib.util.spec_from_file_location("t5_transport", ROOT / "transport.py")
transport = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules), patch.object(sys, "path", [str(ROOT), *sys.path]):
    spec.loader.exec_module(transport)


class TransportTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.policy = {"workspace_id": "w", "mode": "managed"}
        self.control = self.root / "projects.json"
        self.control.write_text(json.dumps({"projects": {"p": self.policy, "q": self.policy}}))
        self.calls = []
        self.guard = Lock()
        self.blocked = Event()
        self.release = Event()
        self.slow = None
        self.fail_publish = False
        self.results = set()
        self.subject = "owner"
        self.writer = True
        test = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def send(self, code, data=None):
                body = b"" if data is None else json.dumps(data).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    self.wfile.write(body)
                except BrokenPipeError:
                    pass

            def do_POST(self):
                service = self.path.split("/")[1]
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.headers.get("Authorization") != f"Bearer {service}-secret":
                    self.send(401)
                    return
                method = body["method"]
                with test.guard:
                    test.calls.append((service, method, body.get("params", {}).get("name")))
                if method == "initialize":
                    result = {"protocolVersion": body["params"]["protocolVersion"],
                              "capabilities": {"tools": {}}, "serverInfo": {"name": "fixture", "version": "1"}}
                elif method.startswith("notifications/"):
                    self.send(202)
                    return
                elif method == "ping":
                    result = {}
                elif method == "tools/list":
                    result = {"tools": [{"name": tool, "inputSchema": {"type": "object"}}
                                        for tool in sorted(transport.TOOLS[service])]}
                elif method == "tools/call":
                    args = body["params"].get("arguments") or {}
                    tool = body["params"]["name"]
                    if tool == "get_job" and args["job_id"] == test.slow:
                        test.blocked.set()
                        if not test.release.wait(8):
                            self.send(503)
                            return
                    if tool == "publish_result":
                        test.results.add(args["job_id"])
                        if test.fail_publish:
                            self.close_connection = True
                            return
                    result = {"content": [], "structuredContent": {
                        "whoami": {"service": "task-mailbox", "subject": test.subject, "t5_routing": True},
                        "list_instances": {"instances": [{"instance_id": "tencent", "workspace_ids": ["w"]}],
                                           "t5_writer": test.writer},
                        "list_events": {"events": [], "has_more": False, "next_cursor": args.get("cursor")},
                        "get_job": {"job_id": args.get("job_id"),
                                    "latest_result_version": int(args.get("job_id") in test.results),
                                    "payload": {"recipient": "cloud-dot", "target": {
                                        "project_id": "q" if args.get("job_id", "").endswith("-q") else "p"},
                                        "private": "a private body"}},
                        "get_result": {"version": 1, "private": "a private result"},
                        "publish_result": {"version": 1},
                        "get_t5_binding": {"t5_binding": {}},
                    }[tool]}
                else:
                    self.send(200, {"jsonrpc": "2.0", "id": body.get("id"),
                                    "error": {"code": -32601, "message": "unsupported fixture method"}})
                    return
                self.send(200, {"jsonrpc": "2.0", "id": body["id"], "result": result})

            def do_DELETE(self):
                self.send(405)

            def do_GET(self):
                self.send(405)

            def log_message(self, *_):
                pass

        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.release.set)
        port = server.server_port
        self.access = self.enterContext(patch.object(transport, "access", side_effect=lambda service: service + "-secret"))
        self.enterContext(patch.object(transport, "origin", side_effect=lambda service: f"http://127.0.0.1:{port}/{service}"))
        self.enterContext(patch.object(transport, "PYTHON", sys.executable))
        self.enterContext(patch.object(transport, "CONTROL", self.control))
        self.trace = self.enterContext(redirect_stdout(io.StringIO()))

    @staticmethod
    def source(project=None):
        return SimpleNamespace(project=project, workspace="w", mailbox_subject="owner")

    def count(self, service, method, tool=None):
        with self.guard:
            return self.calls.count((service, method, tool))

    def test_one_child_and_one_session_per_project_route(self):
        with transport.Transport(self.source()) as inbox:
            process = inbox.broker.process
            self.assertEqual(inbox.mail("events", "111")["next_cursor"], 111)
            for job in ("t5-one-p", "t5-two-p"):
                self.assertEqual(inbox.mail("job", job, project_hint="p")["job"]["job_id"], job)
                call = inbox.for_job(self.source("p"), job, self.policy)
                call("multica-backend", "get_t5_binding", {"job_id": job})
                call("mailbox", "get_job", {"job_id": job})
                self.assertIs(inbox.broker.process, process)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(self.count("mailbox", "initialize"), 2)
        self.assertEqual(self.count("multica-backend", "initialize"), 1)
        self.assertEqual(self.count("mailbox", "tools/call", "get_job"), 4)
        self.assertEqual(self.access.call_count, 3)
        logs = self.trace.getvalue()
        self.assertNotIn("mailbox-secret", logs)
        self.assertNotIn("private", logs)
        self.assertNotIn("t5-one-p", logs)
        rows = [json.loads(line) for line in logs.splitlines()]
        self.assertTrue(any(row["phase"] == "initialize" for row in rows))
        self.assertTrue(any(row["phase"] == "call" and row["job_sha256"] == sha256(b"t5-one-p").hexdigest() for row in rows))

    def test_slow_job_in_one_project_does_not_stop_another(self):
        self.slow = "t5-slow-p"
        with transport.Transport(self.source()) as inbox:
            def read_only(job, project):
                inbox.mail("job", job, project_hint=project)
                call = inbox.for_job(self.source(project), job, self.policy)
                return call("multica-backend", "get_t5_binding", {"job_id": job})
            with ThreadPoolExecutor(2) as workers:
                slow = workers.submit(read_only, self.slow, "p")
                try:
                    self.assertTrue(self.blocked.wait(4))
                    fast = workers.submit(read_only, "t5-fast-q", "q")
                    self.assertEqual(fast.result(timeout=4), {"t5_binding": {}})
                    self.assertFalse(slow.done())
                finally:
                    self.release.set()
                self.assertEqual(slow.result(timeout=4), {"t5_binding": {}})
        self.assertEqual(self.count("mailbox", "initialize"), 2)
        self.assertEqual(self.count("multica-backend", "initialize"), 2)

    def test_lost_write_ack_only_recovers_by_explicit_read(self):
        self.fail_publish = True
        self.enterContext(patch.object(transport, "PUBLISH_TIMEOUT", 1))
        job = "t5-one-p"
        with transport.Transport(self.source()) as inbox:
            inbox.mail("job", job)
            publish = inbox.for_job(self.source("p"), job, self.policy)
            with self.assertRaisesRegex(RuntimeError, "MCP response unconfirmed"):
                publish("mailbox", "publish_result", {"job_id": job})
            with self.assertRaisesRegex(RuntimeError, "MCP project unavailable"):
                publish("mailbox", "publish_result", {"job_id": job})
            restored = inbox.mail("job", job, project_hint="p")
            self.assertEqual(restored["job"]["latest_result_version"], 1)
            self.assertEqual(restored["results"][0]["version"], 1)
            with self.assertRaisesRegex(ValueError, "writer policy mismatch"):
                inbox.for_job(self.source("p"), job, self.policy)
        self.assertEqual(self.count("mailbox", "tools/call", "publish_result"), 1)
        self.assertEqual(self.count("mailbox", "initialize"), 2)

    def test_project_mode_and_both_historical_jobs_block_before_write(self):
        with transport.Transport(self.source()) as inbox:
            for job in transport.HISTORICAL_JOBS:
                inbox.mail("job", job, project_hint="p")
                call = inbox.for_job(self.source("p"), job, self.policy)
                with self.assertRaisesRegex(ValueError, "writes disabled"):
                    call("mailbox", "publish_result", {"job_id": job})
            job = "t5-one-p"
            with self.assertRaisesRegex(ValueError, "requires reconciliation"):
                inbox.mail("job", job, project_hint="q")
            inbox.mail("job", job, project_hint="p")
            call = inbox.for_job(self.source("p"), job, self.policy)
            with self.assertRaisesRegex(ValueError, "job changed"):
                call("mailbox", "publish_result", {"job_id": "t5-unrelated"})
            with self.assertRaisesRegex(ValueError, "project changed"):
                call("multica-backend", "reply_issue_thread", {"project_id": "q", "workspace_id": "w"})
            self.control.write_text(json.dumps({"projects": {"p": {**self.policy, "mode": "observe"}}}))
            with self.assertRaisesRegex(ValueError, "cutover changed"):
                call("mailbox", "publish_result", {"job_id": job})
        self.assertEqual(self.count("mailbox", "tools/call", "publish_result"), 0)
        self.assertEqual(self.count("multica-backend", "tools/call", "reply_issue_thread"), 0)

    def test_bad_identity_closes_read_path(self):
        self.subject = "another"
        with transport.Transport(self.source()) as inbox:
            with self.assertRaisesRegex(ValueError, "identity changed"):
                inbox.mail("events", 0)
            with self.assertRaisesRegex(RuntimeError, "MCP project unavailable"):
                inbox.mail("events", 0)
        self.assertEqual(self.count("mailbox", "tools/call", "whoami"), 1)
        self.assertEqual(self.count("mailbox", "tools/call", "list_events"), 0)
