"""Verify the fenced original reply using two real isolated OAuth registrations."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID

from fastmcp.server.auth.auth import AccessToken
from fastmcp.server.auth.oauth_proxy.upstream import AsyncOAuth2Client
from fastmcp.server.auth.providers.github import GitHubTokenVerifier
from starlette.testclient import TestClient

from multica_backend.auth import GitHubOAuth
from multica_backend.gateway import TOOL_CATALOG
from multica_backend.server import build_app
from multica_backend.t5_reply_fence import T5ReplyFence
from test_gateway_http import GatewayFixture, PUBLIC, exchange_details, oauth_environment, register, request


def route():
    return {"instance_id": "fixture", "target_type": "agent",
            **{field: str(UUID(int=i)) for i, field in enumerate(
                ("workspace_id", "project_id", "issue_id", "thread_id", "parent_id", "target_id", "request_id"), 160)}}


def reply(client, token, args, **headers):
    result = request(client, "tools/call", {"name": "reply_issue_thread", "arguments": args},
                     bearer=token, **headers)
    return result.json()["result"]["structuredContent"]


class ReplyFenceTests(unittest.TestCase):
    def test_same_github_identity_different_registered_client_and_refresh(self):
        async def exchange_upstream(_client, **parameters):
            self.assertEqual(parameters["code"], "isolated-code")
            return {"access_token": "fixture-upstream", "refresh_token": "fixture-upstream-refresh",
                    "expires_in": 3600, "scope": "read:user", "token_type": "Bearer"}

        async def refresh_upstream(_client, **parameters):
            self.assertEqual(parameters["refresh_token"], "fixture-upstream-refresh")
            return {"access_token": "fixture-upstream", "refresh_token": "fixture-upstream-rotated",
                    "expires_in": 3600, "scope": "read:user", "token_type": "Bearer"}

        async def verify_upstream(_verifier, token):
            self.assertEqual(token, "fixture-upstream")
            return AccessToken(token=token, subject="42", client_id="42", scopes=["read:user"],
                               claims={"login": "fixture"})

        with (tempfile.TemporaryDirectory() as directory,
              patch.dict("os.environ", oauth_environment(Path(directory))),
              patch.object(AsyncOAuth2Client, "fetch_token", exchange_upstream),
              patch.object(AsyncOAuth2Client, "refresh_token", refresh_upstream),
              patch.object(GitHubTokenVerifier, "verify_token", verify_upstream)):
            oauth = GitHubOAuth.from_env()
            gateway = GatewayFixture()
            with TestClient(build_app(gateway, TOOL_CATALOG, oauth), base_url=oauth.public_origin,
                            follow_redirects=False) as client:
                old_client, worker_client = register(client), register(client)
                self.assertNotEqual(old_client, worker_client)
                old = client.post("/token", data=exchange_details(client, old_client)).raise_for_status().json()
                worker = client.post("/token", data=exchange_details(client, worker_client)).raise_for_status().json()
            frozen_route = route()
            args = {**frozen_route, "content": "受控签收"}
            fence = T5ReplyFence.parse(dict(**frozen_route, principal="github:42", oauth_client_id=worker_client))
            reopened = GitHubOAuth.from_env()
            with TestClient(build_app(gateway, TOOL_CATALOG, reopened, t5_reply_fence=fence),
                            base_url=reopened.public_origin, follow_redirects=False) as client:
                rejected = {"error": {"code": "t5_reply_writer_rejected"}}
                self.assertEqual(reply(client, old["access_token"], args,
                                       **{"X-OAuth-Client-ID": worker_client}), rejected)
                fake = {**args, "request_id": str(UUID(int=999))}
                self.assertEqual(reply(client, worker["access_token"], fake), rejected)
                fake = {**args, "target_id": str(UUID(int=999))}
                self.assertEqual(reply(client, worker["access_token"], fake), rejected)
                upper = {**args, "parent_id": args["parent_id"].upper(), "issue_id": args["issue_id"].upper()}
                self.assertEqual(reply(client, old["access_token"], upper), rejected)
                self.assertEqual(gateway.calls, [])
                for token, marker in ((old["access_token"], None), (worker["access_token"], True)):
                    listing = request(client, "tools/call", {"name": "list_instances"},
                                      bearer=token).json()["result"]["structuredContent"]
                    self.assertEqual(listing.get("t5_writer"), marker)
                visible = request(client, "tools/list", bearer=worker["access_token"]).json()["result"]["tools"]
                self.assertEqual([item["name"] for item in visible if not item["annotations"]["readOnlyHint"]],
                                 ["reply_issue_thread"])
                unexpected = request(client, "tools/call", {"name": "dispatch_issue"},
                                     bearer=worker["access_token"]).json()["result"]["structuredContent"]
                self.assertEqual(unexpected, rejected)
                self.assertEqual(reply(client, worker["access_token"], args),
                                 {"principal": "github:42", "action": "reply_issue_thread"})
                refreshed = client.post("/token", data={"client_id": worker_client, "grant_type": "refresh_token",
                                                       "refresh_token": worker["refresh_token"],
                                                       "resource": PUBLIC + "/mcp"}).raise_for_status().json()
                self.assertEqual(reply(client, refreshed["access_token"], args),
                                 {"principal": "github:42", "action": "reply_issue_thread"})
                untouched = {**args, "parent_id": str(UUID(int=999))}
                self.assertEqual(reply(client, worker["access_token"], untouched), rejected)
                self.assertEqual(reply(client, old["access_token"], untouched),
                                 {"principal": "github:42", "action": "reply_issue_thread"})
        self.assertEqual(gateway.calls, [("github:42", "list_instances", {})] * 2
                         + [("github:42", "reply_issue_thread", current)
                            for current in (args, args, untouched)])

    def test_policy_rejects_malformed_or_unprotected_configuration(self):
        fields = {**route(), "oauth_client_id": "worker-client", "principal": "github:42"}
        with self.assertRaises(ValueError):
            T5ReplyFence.parse({**fields, "request_id": "wrong"})
        with self.assertRaises(ValueError):
            T5ReplyFence.parse({**fields, "unknown": "field"})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fence.json"
            path.write_text(json.dumps(fields))
            with patch.dict("os.environ", {"MULTICA_MCP_T5_REPLY_FENCE": str(path)}):
                path.chmod(0o640)
                self.assertEqual(T5ReplyFence.from_env(), T5ReplyFence.parse(fields))
                path.chmod(0o664)
                with self.assertRaises(ValueError):
                    T5ReplyFence.from_env()


if __name__ == "__main__":
    unittest.main()
