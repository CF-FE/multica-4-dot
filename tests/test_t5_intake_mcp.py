"""Run the registrar CLI through an isolated Decision Service MCP listener."""

import asyncio
from importlib.util import find_spec
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import unittest

import test_t5_intake_standard
from test_t5_intake_standard import APPROVER, ISSUE, LEAD, PARENT, PROJECT, WORKSPACE


@unittest.skipUnless(all(find_spec(name) for name in ("decision_service", "uvicorn", "httpx2")),
                     "requires the Decision Service runtime")
class StandardRegistrarMCPTests(unittest.TestCase):
    def test_cli_without_local_projection_uses_the_real_project_scoped_decision_tool(self):
        import uvicorn
        from decision_service.app import create_app
        from decision_service.dot_poll import mcp_connection
        from decision_service.settings import Settings
        from t5_handoff.host import register_standard

        fixture = test_t5_intake_standard.StandardIntakeTests()
        fixture.setUp()
        root = Path(self.enterContext(TemporaryDirectory()))
        secret_file = root / "fixture-secret"
        secret_file.write_text("z" * 64)
        secret_file.chmod(0o600)
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        project_policy = {
            "workspace_id": WORKSPACE, "workspace_slug": "work-space", "write_enabled": True,
            "approver_ids": [APPROVER], "web_origin": "http://multica.example:3000",
            "api_origin": origin, "token_file": secret_file,
            "t5_relay": {"enabled": True, "instance_id": "tencent"},
        }
        callers = {
            token: {"caller_scope": caller, "project_ids": [PROJECT], "bank_ids": [],
                    "v1_enabled": False, "v2_grants": {PROJECT: grants}}
            for token, caller, grants in (("fixture-registrar", f"multica-agent-{LEAD}", ["register"]),
                                          ("fixture-read", "isolated-observer", ["approval_read"]))
        }
        settings = Settings(db_path=root / "decisions.db", callers=callers,
                            approval_projects={PROJECT: project_policy}, mcp_allowed_hosts=["127.0.0.1"],
                            github_oauth={
                                "public_base_url": "https://example.test",
                                "principals": {"github:other": f"multica-agent-{LEAD}"},
                                "allowed_client_redirect_uris": ["https://caller.example.test/oauth/callback"],
                                "client_id": "fixture-upstream", "client_secret": "isolated-upstream-secret",
                                "signing_key": "s" * 48,
                                "confidential_clients": {
                                    "decision-private-" + "a" * 32: {
                                        "github_principal": "github:fixture", "caller_scope": "g8-private-approval",
                                        "project_id": PROJECT, "redirect_uri": "https://private.example.test/callback",
                                        "client_secret_file": secret_file, "enabled": True,
                                        "permissions": ["approval_read", "approval_attest"],
                                    },
                                },
                            })
        app = create_app(settings)
        rows = fixture.thread["comments"]

        @app.get(f"/api/issues/{ISSUE}")
        def issue_fixture():
            return fixture.issue

        @app.get(f"/api/issues/{ISSUE}/comments")
        def comments_fixture(thread: str):
            self.assertEqual(thread, PARENT)
            return rows

        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()

        def close():
            server.should_exit = True
            worker.join(timeout=5)

        self.addCleanup(close)
        deadline = monotonic() + 5
        while not server.started and worker.is_alive() and monotonic() < deadline:
            sleep(0.01)
        self.assertTrue(server.started)

        cli = root / "multica"
        cli.write_text(f"#!{sys.executable}\n"
                       "import json, os, sys\n"
                       "from pathlib import Path\n"
                       "assert 'DECISION_SERVICE_TOKEN' not in os.environ\n"
                       "args = sys.argv[1:]\n"
                       "if args[0] == '--workspace-id':\n"
                       "    args = args[2:]\n"
                       "data = json.loads((Path(__file__).parent / 'native.json').read_text())\n"
                       "print(json.dumps(data[' '.join(args[:2])]))\n")
        cli.chmod(0o700)
        state = root / "native.json"

        def save_native_rows():
            state.write_text(json.dumps({"issue get": dict(fixture.issue, identifier="FIX-1"),
                                         "project get": fixture.project, "issue comment": rows}))

        def run(*args, token="fixture-registrar", request_input=False):
            return subprocess.run([sys.executable, "-B", "-m", "t5_handoff.standard", "FIX-1", *args],
                                  input=json.dumps(fixture.request) if request_input else "",
                                  env=dict(os.environ, PATH=f"{root}{os.pathsep}{os.environ['PATH']}",
                                           DECISION_SERVICE_URL=origin,
                                           DECISION_SERVICE_TOKEN=token),
                                  text=True, capture_output=True, timeout=15)

        save_native_rows()
        draft = run(request_input=True)
        self.assertEqual(draft.returncode, 0, draft.stderr)
        self.assertEqual(json.loads(draft.stdout), fixture.draft)
        self.assertEqual(rows[1]["content"].splitlines()[-1], json.loads(draft.stdout)["parent_line"])
        restored = run("--parent", PARENT)
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(json.loads(restored.stdout), fixture.bind())

        denied = run("--parent", PARENT, token="fixture-read")
        self.assertEqual(denied.returncode, 2, denied.stderr)
        self.assertEqual(denied.stdout, "")
        self.assertIn("forbidden_scope", denied.stderr)
        self.assertNotIn("ExceptionGroup", denied.stderr)

        unauthenticated = run("--parent", PARENT, token="unknown-fixture")
        self.assertEqual(unauthenticated.returncode, 2, unauthenticated.stderr)
        self.assertEqual(unauthenticated.stdout, "")
        self.assertNotIn("ExceptionGroup", unauthenticated.stderr)

        legacy = root / "legacy.json"
        legacy.write_text(json.dumps({PROJECT: fixture.enrollment}))
        bypass = run("--parent", PARENT, "--enrollments", str(legacy), token="fixture-read")
        self.assertEqual(bypass.returncode, 2)
        self.assertEqual(bypass.stdout, "")
        self.assertIn("offline_projection_preview_only", bypass.stderr)
        preview = run("--preview", "--enrollments", str(legacy), token="unused", request_input=True)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertEqual(json.loads(preview.stdout), {"preview": True, **fixture.draft})

        async def register():
            persisted = {}
            original = fixture.bind()

            async def mailbox(name, args):
                if name == "submit_job":
                    self.assertEqual(args, original["submit_job"])
                    persisted[args["job_id"]] = args
                    return {}
                self.assertEqual(name, "get_job")
                return persisted[args["job_id"]]

            for _ in range(2):
                async with mcp_connection(f"{origin}/mcp", "fixture-registrar", 5) as decisions:
                    saved = await register_standard(decisions, mailbox, project=fixture.project, issue=fixture.issue,
                                                    thread=fixture.thread, parent_id=PARENT)
                    self.assertEqual(saved, original["submit_job"])
            self.assertEqual(len(persisted), 1)

        asyncio.run(register())


if __name__ == "__main__":
    unittest.main()
