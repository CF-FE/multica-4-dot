"""Exercise new workspace projects through the real registrar and G8 MCP paths."""

import asyncio
import base64
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib.util import find_spec
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import UUID


def uid(value):
    return str(UUID(int=value))


WORKSPACE, LEAD, LEAD_OWNER, WITNESS_USER, READER, APPROVER, DELEGATOR = map(uid, range(700, 707))
PUBLIC = "https://delegation.example.test"
CALLBACK = "https://g8.example.test/callback"
CLIENT_ID = "decision-private-" + "g" * 48
CLIENT_SECRET = "z" * 64
REGISTRAR_TOKEN = "mds_" + "p" * 52
WORKER_TOKEN = "mds_" + "w" * 52
VERIFIER = "v" * 64
CHALLENGE = base64.urlsafe_b64encode(sha256(VERIFIER.encode()).digest()).decode().rstrip("=")


@unittest.skipUnless(all(find_spec(name) for name in ("decision_service", "uvicorn", "httpx2")),
                     "requires the Decision Service runtime")
class DelegatedRegistrarMCPTests(unittest.TestCase):
    """The native API and GitHub upstream are fixtures; OAuth and Decision MCP are actual."""

    def start(self):
        import uvicorn
        from decision_service import t5_policy
        from decision_service.app import create_app
        from decision_service.settings import Settings
        from fastapi import HTTPException, Request
        from fastmcp.server.auth.providers.github import GitHubTokenVerifier
        from fastmcp.server.auth.oauth_proxy.upstream import AsyncOAuth2Client
        from fastmcp.server.auth.auth import AccessToken

        root = Path(self.enterContext(TemporaryDirectory()))
        self.policy_file = root / "policy.json"
        native_token = root / "native-token"
        secret = root / "private-secret"
        native_token.write_text("fixture-native-reader")
        secret.write_text(CLIENT_SECRET)
        for path in (native_token, secret):
            path.chmod(0o600)
        listener = self.enterContext(socket.socket())
        listener.bind(("127.0.0.1", 0))
        self.origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        now = datetime.now(timezone.utc).replace(microsecond=0)
        earlier = now - timedelta(hours=3)
        self.boundary = (now - timedelta(hours=2)).isoformat()
        self.created = (now - timedelta(hours=1)).isoformat()
        self.parent_time = (now - timedelta(minutes=25)).isoformat()
        self.roles = {LEAD_OWNER: "member", WITNESS_USER: "member", READER: "member",
                      APPROVER: "owner", DELEGATOR: "admin"}
        self.joined = earlier.isoformat()
        self.projects = {}
        self.issues = {}
        self.comments = {}
        self.private_members = {}
        self.leads = {LEAD: {"id": LEAD, "workspace_id": WORKSPACE, "owner_id": LEAD_OWNER,
                             "created_at": self.joined, "archived_at": None}}
        self.calls = []
        self.policy = {
            "workspace_relays": {WORKSPACE: {
                "enabled": True, "instance_id": "tencent", "delegation_id": "w-generation-1",
                "eligible_after": self.boundary, "delegated_by": DELEGATOR,
                "witness_scope": "g8-private-approval", "witness_user_id": WITNESS_USER,
                "excluded_projects": [],
                "native": {"web_origin": PUBLIC, "api_origin": self.origin, "workspace_slug": "isolated",
                           "token_file": str(native_token), "expected_user_id": READER, "approver_ids": [APPROVER]},
            }},
        }
        self.save_policy()
        if hasattr(t5_policy, "POLICY_OWNER_UID"):
            self.enterContext(patch.object(t5_policy, "POLICY_OWNER_UID", os.getuid()))

        async def exchange_upstream(_client, *, url, **params):
            login = params["code"]
            return {"access_token": f"access-{login}", "refresh_token": f"refresh-{login}",
                    "scope": "read:user", "token_type": "Bearer", "expires_in": 3600}

        async def refresh_upstream(_client, *, url, refresh_token, **_params):
            login = refresh_token.removeprefix("refresh-")
            return {"access_token": f"access-{login}", "refresh_token": f"refresh-{login}",
                    "scope": "read:user", "token_type": "Bearer", "expires_in": 3600}

        async def github_identity(_verifier, token):
            return AccessToken(token=token, claims={"login": token.removeprefix("access-")},
                               scopes=["read:user"], client_id=CLIENT_ID)

        self.enterContext(patch.object(AsyncOAuth2Client, "fetch_token", exchange_upstream))
        self.enterContext(patch.object(AsyncOAuth2Client, "refresh_token", refresh_upstream))
        self.enterContext(patch.object(GitHubTokenVerifier, "verify_token", github_identity))
        settings = Settings(db_path=root / "decision.db", approval_projects={},
                            t5_relay_policy_file=self.policy_file, mcp_allowed_hosts=["127.0.0.1"],
                            callers={
                                REGISTRAR_TOKEN: {"caller_scope": f"multica-agent-{LEAD}", "project_ids": [],
                                                  "bank_ids": [], "v1_enabled": False},
                                WORKER_TOKEN: {"caller_scope": "fixture-worker", "project_ids": [],
                                               "bank_ids": [], "v1_enabled": False},
                                "fixture-public": {"caller_scope": "fixture-shared-oauth", "project_ids": [],
                                                   "bank_ids": [], "v1_enabled": False},
                            },
                            github_oauth={"public_base_url": PUBLIC, "client_id": "fixture-upstream",
                                          "client_secret": "isolated-upstream-secret", "signing_key": "s" * 48,
                                          "principals": {"github:public-fixture": "fixture-shared-oauth"},
                                          "allowed_client_redirect_uris": ["https://registrar.example.test/callback"],
                                          "confidential_clients": {CLIENT_ID: {
                                              "github_principal": "github:g8-fixture", "caller_scope": "g8-private-approval",
                                              "redirect_uri": CALLBACK, "client_secret_file": secret,
                                              "enabled": True, "t5_workspace_only": True,
                                          }}})
        self.settings_export = root / "settings.json"
        self.settings_export.write_text(json.dumps(settings.model_dump(mode="json", include={
            "db_path", "approval_projects", "github_oauth", "t5_relay_policy_file", "timeout_seconds", "callers",
        })))
        self.settings_export.chmod(0o600)
        self.app = app = create_app(settings)

        @app.get("/api/{path:path}")
        def native(path: str, request: Request):
            if (request.headers.get("Authorization") != "Bearer fixture-native-reader"
                    or request.headers.get("X-Workspace-ID") != WORKSPACE):
                raise HTTPException(401)
            self.calls.append(path)
            if path == "me":
                return {"id": READER}
            if path == f"workspaces/{WORKSPACE}/members":
                return [{"user_id": user, "workspace_id": WORKSPACE, "role": role, "joined_at": self.joined}
                        for user, role in self.roles.items()]
            kind, object_id, *extra = path.split("/")
            if kind == "projects" and object_id in self.projects:
                if not extra:
                    return self.projects[object_id]
                if extra == ["members"]:
                    members = [{"user_id": member, "project_id": object_id, "created_at": self.joined}
                               for member in self.private_members[object_id]]
                    return {"members": members, "total": len(members)}
            if kind == "agents" and object_id in self.leads and not extra:
                return self.leads[object_id]
            if kind == "issues" and object_id in self.issues:
                if not extra:
                    return self.issues[object_id]
                if extra == ["comments"]:
                    return self.comments[object_id]
            raise HTTPException(404)

        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()

        def close():
            server.should_exit = True
            thread.join(timeout=5)

        self.addCleanup(close)
        end = monotonic() + 5
        while not server.started and thread.is_alive() and monotonic() < end:
            sleep(0.01)
        self.assertTrue(server.started)

    def save_policy(self):
        candidate = self.policy_file.with_suffix(".new")
        candidate.write_text(json.dumps(self.policy))
        candidate.chmod(0o600)
        candidate.replace(self.policy_file)

    def grant_client(self):
        from fastapi.testclient import TestClient
        # The provider's Secure consent cookies require an HTTPS browser origin.
        with closing(TestClient(self.app, base_url=PUBLIC, follow_redirects=False)) as client:
            start = client.get("/authorize", params={
                "client_id": CLIENT_ID, "redirect_uri": CALLBACK, "response_type": "code", "scope": "read:user",
                "code_challenge": CHALLENGE, "code_challenge_method": "S256", "resource": PUBLIC + "/mcp",
                "state": "isolated-original-session",
            })
            self.assertTrue(start.is_redirect, start.text)
            txn = parse_qs(urlsplit(start.headers["location"]).query)["txn_id"][0]
            consent = client.get("/consent", params={"txn_id": txn}).raise_for_status()
            csrf = re.search(r'name="csrf_token" value="([^"]+)"', consent.text)[1]
            next_hop = client.post("/consent", data={"txn_id": txn, "csrf_token": csrf, "action": "approve"})
            state = parse_qs(urlsplit(next_hop.headers["location"]).query)["state"][0]
            callback = client.get("/auth/callback", params={"state": state, "code": "g8-fixture"})
            callback_url = urlsplit(callback.headers["location"])
            self.assertEqual(f"{callback_url.scheme}://{callback_url.netloc}{callback_url.path}", CALLBACK)
            query = parse_qs(callback_url.query)
            self.assertEqual(query["state"], ["isolated-original-session"])
            return client.post("/token", data={
                "grant_type": "authorization_code", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                "code": query["code"][0], "redirect_uri": CALLBACK, "code_verifier": VERIFIER,
            }).raise_for_status().json()

    def refresh_client(self, tokens):
        import httpx
        return httpx.post(self.origin + "/token", data={
            "grant_type": "refresh_token", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
            "refresh_token": tokens["refresh_token"],
        }, timeout=5).raise_for_status().json()

    def add_project(self, index, *, visibility="workspace"):
        project, issue, parent = map(uid, (800 + index, 900 + index, 1000 + index))
        self.projects[project] = dict(id=project, workspace_id=WORKSPACE, lead_type="agent", lead_id=LEAD,
                                      visibility=visibility, status="in_progress", name="同一显示名",
                                      created_at=self.created, updated_at=self.created, archived_at=None)
        self.issues[issue] = dict(id=issue, workspace_id=WORKSPACE, project_id=project,
                                 identifier=f"FIX-{index}", status="todo")
        self.comments[issue] = [dict(id=parent, issue_id=issue, parent_id=None, type="comment", author_type="agent",
                                     author_id=LEAD, created_at=self.parent_time, updated_at=self.parent_time,
                                     content="请示", deleted_at=None, revision=1)]
        if visibility == "private":
            self.private_members[project] = {LEAD_OWNER, WITNESS_USER, APPROVER, READER}
        return project, issue, parent

    def multica(self, workspace, *args):
        if args[:2] == ("issue", "get"):
            return next(issue.copy() for issue in self.issues.values() if args[2] in (issue["id"], issue["identifier"]))
        if args[:2] == ("project", "get"):
            return self.projects[args[2]].copy()
        self.assertEqual(args[:3], ("issue", "comment", "list"))
        self.assertEqual(workspace, WORKSPACE)
        self.assertEqual(args[5], self.comments[args[3]][0]["id"])
        return deepcopy(self.comments[args[3]])

    @staticmethod
    def query(project):
        return dict(project_id=project, workspace_id=WORKSPACE, instance_id="tencent")

    def worker_read(self, project, request):
        # This is a fresh service reader process using the shared policy and
        # original Decision Service SQLite, independent of both OAuth sessions.
        source = r"""
import json, os, sys
from pathlib import Path
from decision_service import t5_policy
from decision_service.t5_workspace import workspace_enrollment
from t5_handoff.approval_read import read_approval
t5_policy.POLICY_OWNER_UID = os.getuid()
settings = json.loads(Path(sys.argv[1]).read_text())
workspace, project, request = sys.argv[2:]
entry, policy = workspace_enrollment(settings, workspace, project, request_id=request)
approval = read_approval(project, request, projection={
    "approval_projects": {project: policy}, "db_path": settings["db_path"],
})
print(json.dumps({"entry": entry, "approval": approval}, ensure_ascii=False))
"""
        output = subprocess.run([sys.executable, "-B", "-c", source, str(self.settings_export),
                                 WORKSPACE, project, request], text=True, capture_output=True, timeout=10)
        self.assertEqual(output.returncode, 0, output.stderr)
        return json.loads(output.stdout)

    def test_dynamic_projects_with_no_project_entries_register_and_attest_through_restricted_mcp(self):
        from decision_service.dot_poll import PollError, mcp_connection
        from t5_handoff.host import register_standard
        from t5_handoff.standard import prepare_card, read_current_origin

        self.start()
        projects = [self.add_project(1), self.add_project(2), self.add_project(3, visibility="private")]
        first = self.grant_client()
        request = dict(request_key="original-work", version="r2", subject="同一业务对象",
                       business_action="核对原稿", boundary="仅转达决定与具名签收")
        saved = {}
        callbacks = []

        async def mailbox(tool, args):
            if tool == "submit_job":
                saved.setdefault(args["job_id"], args)
                self.assertEqual(saved[args["job_id"]], args)
                return {}
            self.assertEqual(tool, "get_job")
            return saved[args["job_id"]]

        async def origin(**scope):
            return await read_current_origin(**scope, read=self.multica)

        async def scenario():
            for project, issue, parent in projects:
                card = self.issues[issue]["identifier"]
                async with mcp_connection(self.origin + "/mcp", REGISTRAR_TOKEN, 5) as registrar:
                    draft = await prepare_card(card, request, decisions=registrar, read=self.multica)
                    self.assertEqual(draft["routing"]["status"], "worker_cutover_unconfirmed")
                    self.assertEqual(draft["routing"]["delegation_id"], "w-generation-1")
                    self.assertFalse(saved.get(draft["job_id"]))
                    self.comments[issue][0]["content"] += "\n" + draft["parent_line"]
                async with mcp_connection(self.origin + "/mcp", REGISTRAR_TOKEN, 5) as registrar:
                    prepared = await prepare_card(card, parent=parent, decisions=registrar, read=self.multica)
                    self.assertEqual(prepared["submit_job"]["job_id"], draft["job_id"])
                    registered = await register_standard(registrar, mailbox, project=self.projects[project],
                                                         issue=self.issues[issue],
                                                         thread={"instance_id":"tencent"},
                                                         parent_id=parent, read_origin=origin)
                    self.assertEqual(registered, prepared["submit_job"])
                    lookup = dict(project_id=project, request_id=draft["request_id"])
                    decision = dict(decision="approved", approver_id=APPROVER, reply_ref=f"fixture:g8:{parent}")
                    with self.assertRaisesRegex(PollError, "forbidden_scope"):
                        await registrar("record_approval_reply", {**lookup, **decision})
                    plain = dict(project_id=project, request_id=f"non-t5-{parent}",
                                 issue_ref=prepared["open_approval_request"]["issue_ref"],
                                 scope="补录、发布、付费执行")
                    with self.assertRaisesRegex(PollError, "forbidden_scope"):
                        await registrar("open_approval_request", plain)
                    callbacks.append((lookup, decision, prepared["open_approval_request"]))
            refreshed = self.refresh_client(first)
            self.assertNotEqual(refreshed["refresh_token"], first["refresh_token"])
            async with mcp_connection(self.origin + "/mcp", refreshed["access_token"], 5) as g8:
                for lookup, decision, expected in callbacks:
                    identity = await g8("get_approval_connection",
                                        dict(project_id=lookup["project_id"], workspace_id=WORKSPACE))
                    self.assertEqual(identity["caller_scope"], "g8-private-approval")
                    self.assertEqual(set(identity["permissions"]), {"approval_read", "approval_attest"})
                    pending = await g8("get_approval_request", lookup)
                    self.assertEqual(pending["status"], "pending")
                    with self.assertRaisesRegex(PollError, "forbidden_scope"):
                        await g8("open_approval_request", expected)
                    approved = await g8("record_approval_reply", {**lookup, **decision})
                    self.assertEqual(approved["status"], "approved")
                    self.assertEqual(approved["attested_by"], "g8-private-approval")
                    readback = await g8("get_approval_request", lookup)
                    self.assertEqual({key: readback[key] for key in approved}, approved)
                    self.assertEqual((readback["delegation_id"], readback["eligible_after"]),
                                     ("w-generation-1", self.created))
            async with mcp_connection(self.origin + "/mcp", WORKER_TOKEN, 5) as worker:
                lookup, decision, _ = callbacks[0]
                with self.assertRaisesRegex(PollError, "forbidden_scope"):
                    await worker("record_approval_reply", {**lookup, **decision})
                with self.assertRaisesRegex(PollError, "forbidden_scope"):
                    await worker("get_t5_enrollment", self.query(projects[0][0]))

        asyncio.run(scenario())
        self.assertEqual(len(saved), 3)
        self.assertEqual(set(self.policy), {"workspace_relays"})
        project, issue, parent = projects[0]
        lookup, _, original = callbacks[0]
        before = self.worker_read(project, lookup["request_id"])
        self.assertEqual(before["entry"]["eligible_after"], self.created)
        self.assertEqual(before["approval"]["status"], "approved")
        self.assertEqual(before["approval"]["scope"], original["scope"])
        self.assertEqual(before["approval"]["parent_id"], parent)
        self.projects[project]["name"] = "显示名称更新"
        self.projects[project]["updated_at"] = datetime.now(timezone.utc).isoformat()

        async def cosmetic_update():
            async with mcp_connection(self.origin + "/mcp", REGISTRAR_TOKEN, 5) as registrar:
                current = await registrar("get_t5_enrollment", self.query(project))
                self.assertNotEqual(current["eligible_after"], before["entry"]["eligible_after"])
                args = await prepare_card(self.issues[issue]["identifier"], parent=parent,
                                          decisions=registrar, read=self.multica)
                self.assertEqual(args["routing"]["eligible_after"], before["entry"]["eligible_after"])
                self.assertEqual(args["open_approval_request"], original)
                self.assertEqual(await register_standard(registrar, mailbox, project=self.projects[project],
                                                         issue=self.issues[issue],
                                                         thread={"instance_id":"tencent"},
                                                         parent_id=parent, read_origin=origin),
                                 args["submit_job"])

        asyncio.run(cosmetic_update())
        self.assertEqual(self.worker_read(project, lookup["request_id"]), before)
        database = Path(json.loads(self.settings_export.read_text())["db_path"])
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as ledger:
            self.assertEqual(ledger.execute("SELECT count(*), count(decision) FROM v2_approval_requests").fetchone(),
                             (3, 3))
            self.assertEqual(ledger.execute("SELECT count(*) FROM v2_t5_workspace_approvals").fetchone(), (3,))
        self.assertEqual(len(saved), 3)

    def test_explicit_denial_exclusions_and_current_native_roles_narrow_the_workspace_rule(self):
        from decision_service.dot_poll import PollError, mcp_connection
        from t5_handoff.standard import prepare_card

        self.start()
        explicit, excluded, private, normal = [self.add_project(i, visibility="private" if i == 3 else "workspace")
                                              for i in range(1, 5)]
        self.policy["projects"] = {explicit[0]: {"t5_relay": {"instance_id": "tencent", "enabled": False}}}
        self.policy["workspace_relays"][WORKSPACE]["excluded_projects"] = [excluded[0]]
        self.private_members[private[0]].remove(WITNESS_USER)
        self.save_policy()
        request = dict(request_key="original-work", version="r2", subject="真实原稿",
                       business_action="核对边界", boundary="仅转达决定")

        async def check():
            async with mcp_connection(self.origin + "/mcp", REGISTRAR_TOKEN, 5) as registrar:
                for project, issue, _ in (explicit, excluded, private):
                    card = self.issues[issue]["identifier"]
                    with self.subTest(project=project), self.assertRaisesRegex(PollError, "forbidden_scope"):
                        await prepare_card(card, request, decisions=registrar, read=self.multica)
                self.assertEqual((await registrar("get_t5_enrollment", self.query(normal[0])))["source"], "workspace")
                # Dynamic authorization uses current native roles, even in a warm MCP session.
                role = self.roles.pop(WITNESS_USER)
                try:
                    with self.assertRaisesRegex(PollError, "forbidden_scope"):
                        await registrar("get_t5_enrollment", self.query(normal[0]))
                finally:
                    self.roles[WITNESS_USER] = role
                self.projects[normal[0]]["lead_id"] = uid(1420)
                self.leads[uid(1420)] = {**self.leads[LEAD], "id": uid(1420)}
                with self.assertRaisesRegex(PollError, "forbidden_scope"):
                    await registrar("get_t5_enrollment", self.query(normal[0]))
                self.projects[normal[0]]["lead_id"] = LEAD
                self.assertEqual((await registrar("get_t5_enrollment", self.query(normal[0])))["source"], "workspace")

        asyncio.run(check())


if __name__ == "__main__":
    unittest.main()
