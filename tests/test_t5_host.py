"""Connect the ordinary host entry to isolated transports, never to a real private chat."""

from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, skipUnless
from importlib.util import find_spec
from unittest.mock import patch

from test_t5_worker import GRANT, JOB, PAYLOAD, USER, isolated
from decision_service.dot_poll import PollError
from t5_handoff.__main__ import run
from t5_handoff.host import register_standard, submit_request


class StandardRegistration(IsolatedAsyncioTestCase):
    async def test_lost_registration_and_job_ack_read_original(self):
        from test_t5_intake_standard import StandardIntakeTests, PARENT, LEAD, PROJECT, WORKSPACE
        fixture = StandardIntakeTests()
        fixture.setUp()
        calls = []
        params = fixture.bind()

        async def invoke(name, args):
            calls.append(name)
            if name == "get_t5_enrollment":
                self.assertEqual(args, dict(project_id=PROJECT, workspace_id=WORKSPACE, instance_id="tencent"))
                return dict(fixture.enrollment, source="explicit")
            if name in ("open_approval_request", "submit_job"):
                self.assertEqual(args, params[name])
                raise PollError("mcp_call_unconfirmed")
            if name == "get_approval_request":
                return dict(params["open_approval_request"], status="pending", opened_by="multica-agent-"+LEAD)
            self.assertEqual(name, "get_job")
            return params["submit_job"]

        job = await register_standard(invoke, invoke, project=fixture.project, issue=fixture.issue,
                                      thread=fixture.thread, parent_id=PARENT)
        self.assertEqual(job, params["submit_job"])
        self.assertEqual(calls, ["get_t5_enrollment", "open_approval_request", "get_approval_request",
                                 "get_t5_enrollment", "submit_job", "get_job"])

    async def test_registration_never_writes_with_denied_unknown_or_offline_enrollment(self):
        from test_t5_intake_standard import StandardIntakeTests, PARENT, OTHER
        fixture = StandardIntakeTests()
        fixture.setUp()

        async def uncalled(*_):
            self.fail("enrollment denial must not write")

        for result in (PollError("forbidden_scope"), PollError("mcp_call_unconfirmed"), {},
                       fixture.enrollment, dict(fixture.enrollment, source="denied"),
                       dict(fixture.enrollment, source="workspace", project_id=OTHER)):
            calls = []

            async def decision(name, _args):
                calls.append(name)
                if isinstance(result, PollError):
                    raise result
                return result

            with self.subTest(result=result), self.assertRaises(PollError):
                await register_standard(decision, uncalled, project=fixture.project, issue=fixture.issue,
                                        thread=fixture.thread, parent_id=PARENT)
            self.assertEqual(calls, ["get_t5_enrollment"])

        job = fixture.bind()["submit_job"]
        with self.assertRaisesRegex(PollError, "standard_live_entry_required"):
            await submit_request(uncalled, job["job_id"], job["payload"])

    async def test_revocation_after_approval_registration_leaves_the_original_job_unsent(self):
        from test_t5_intake_standard import StandardIntakeTests, PARENT
        fixture = StandardIntakeTests()
        fixture.setUp()
        params = fixture.bind()
        calls = []

        async def decision(name, _args):
            calls.append(name)
            if name == "get_t5_enrollment":
                if len(calls) > 1:
                    raise PollError("forbidden_scope")
                return dict(fixture.enrollment, source="workspace")
            if name == "open_approval_request":
                return {}
            self.assertEqual(name, "get_approval_request")
            return dict(params["open_approval_request"], status="pending",
                        opened_by=params["submit_job"]["payload"]["sender"])

        async def mailbox(*_):
            self.fail("revocation must prohibit new mailbox submission")

        with self.assertRaisesRegex(PollError, "forbidden_scope"):
            await register_standard(decision, mailbox, project=fixture.project, issue=fixture.issue,
                                    thread=fixture.thread, parent_id=PARENT)
        self.assertEqual(calls, ["get_t5_enrollment", "open_approval_request", "get_approval_request",
                                 "get_t5_enrollment"])

    async def test_workspace_registration_rereads_origin_and_authority_in_both_write_phases(self):
        from test_t5_intake_standard import StandardIntakeTests, ISSUE, PARENT, WORKSPACE
        fixture = StandardIntakeTests()
        fixture.setUp()
        fixture.thread["comments"][1]["created_at"] = "2026-12-09T04:00:02Z"
        params = fixture.bind()
        enrollment = dict(fixture.enrollment, source="workspace", delegation_id="workspace-generation-7",
                          eligible_after="2026-12-09T04:00:00Z")
        inputs = dict(project=fixture.project, issue=fixture.issue,
                      thread={**fixture.thread, "comments": []}, parent_id=PARENT)

        for scenario, expected in (
            ("active", None), ("old-parent", "standard_before_eligibility"),
            ("unknown-origin", "standard_origin_unavailable"),
            ("wrong-issue", "standard_origin_changed"),
            ("new-generation", "standard_enrollment_changed"),
            ("scope-revoked", "forbidden_scope"), ("thread-changed", "standard_original_scope"),
            ("old-registration", "standard_before_eligibility"),
        ):
            calls = []
            origin_reads = []

            async def origin(**scope):
                self.assertEqual(scope, dict(workspace_id=WORKSPACE, issue_id=ISSUE, parent_id=PARENT,
                                             instance_id="tencent"))
                origin_reads.append(scope)
                if scenario == "unknown-origin":
                    raise OSError("fixture")
                thread = {**fixture.thread, "comments": [row.copy() for row in fixture.thread["comments"]]}
                if scenario == "old-parent":
                    thread["comments"][1]["created_at"] = enrollment["eligible_after"]
                if scenario == "thread-changed" and len(origin_reads) > 1:
                    thread["comments"][1]["content"] = "changed"
                issue = dict(fixture.issue)
                if scenario == "wrong-issue":
                    issue["id"] = "00000000-0000-0000-0000-000000000025"
                return fixture.project, issue, thread

            async def call(name, args):
                calls.append(name)
                if name == "get_t5_enrollment":
                    if calls.count(name) == 2 and scenario == "new-generation":
                        return dict(enrollment, delegation_id="workspace-generation-8")
                    if calls.count(name) == 2 and scenario == "scope-revoked":
                        raise PollError("forbidden_scope")
                    return enrollment
                if name == "open_approval_request":
                    self.assertEqual(args, params[name])
                    return {}
                if name == "get_approval_request":
                    if scenario == "old-parent":
                        raise PollError("not_found")
                    return dict(params["open_approval_request"], status="pending",
                                opened_by=params["submit_job"]["payload"]["sender"],
                                delegation_id=enrollment["delegation_id"], eligible_after=enrollment["eligible_after"],
                                opened_at=enrollment["eligible_after"] if scenario == "old-registration"
                                else "2026-12-09T04:00:03Z")
                if name == "submit_job":
                    self.assertEqual(args, params[name])
                    return {}
                self.assertEqual(name, "get_job")
                return params["submit_job"]

            with self.subTest(scenario=scenario):
                if expected is None:
                    self.assertEqual(await register_standard(call, call, **inputs, read_origin=origin),
                                     params["submit_job"])
                    self.assertEqual(calls, ["get_t5_enrollment", "open_approval_request", "get_approval_request",
                                             "get_t5_enrollment", "get_approval_request", "submit_job", "get_job"])
                    self.assertEqual(len(origin_reads), 2)
                else:
                    with self.assertRaisesRegex(PollError, expected):
                        await register_standard(call, call, **inputs, read_origin=origin)
                    self.assertNotIn("submit_job", calls)
                    if scenario in {"old-parent", "unknown-origin", "wrong-issue"}:
                        self.assertNotIn("open_approval_request", calls)


class HostIntegration(IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = self.root / "host.json"
        self.settings = dict(principal="dot", member_id=USER, recipient="fixture-dot",
                             mailbox_subject="fixture-dot-subject", requests=[GRANT],
                             mailbox_url="mailbox", multica_url="multica", g8_url="decision")
        self.args = SimpleNamespace(factory="t5_handoff.host:connect", state=self.root / "poll.sqlite",
                                    stop_new=False)
        self.env = dict(T5_HOST_CONFIG=str(self.config), T5_MAILBOX_TOKEN="fixture-mailbox",
                        MULTICA_DOT_TOKEN="fixture-multica", T5_G8_TOKEN="fixture-decision")

    @asynccontextmanager
    async def host(self, decision=None):
        self.config.write_text(json.dumps(self.settings))
        async with isolated(self.args.state) as channels:
            @asynccontextmanager
            async def open_channel(url, token, timeout):
                self.assertEqual(token, "fixture-" + url)
                yield decision if url == "decision" and decision else channels[url]

            with patch.dict(os.environ, self.env), patch("t5_handoff.host.mcp_connection", open_channel):
                yield channels["mailbox"]

    async def test_same_job_recovered_with_only_the_original_delivery_and_mailbox(self):
        async with self.host() as mailbox:
            saved = await submit_request(mailbox, JOB, PAYLOAD)
            self.assertEqual(saved["payload_hash"], GRANT["payload_hash"])
            first = await run(self.args)
            self.assertEqual(first["jobs"][0]["phase"], "delivered", first)
            self.args.stop_new = True
            del os.environ["T5_G8_TOKEN"]
            again = await run(self.args)
            self.assertEqual(first["jobs"], again["jobs"])
            self.assertEqual(len((self.root / "posts").read_text().splitlines()), 1)

    async def test_enroll_after_inbox_cursor_advanced(self):
        self.settings["requests"] = []
        async with self.host():
            first = await run(self.args)
            self.assertEqual(first["jobs"], [])
            self.assertEqual(first["cursor"], 1)
            self.settings["requests"] = [GRANT]
            self.config.write_text(json.dumps(self.settings))
            self.assertEqual((await run(self.args))["jobs"][0]["phase"], "delivered")

    async def test_unrelated_mailbox_or_conflicting_authority_never_delivers(self):
        self.settings["mailbox_subject"] = "different-subject"
        async with self.host():
            with self.assertRaisesRegex(PollError, "mailbox_identity_changed"):
                await run(self.args)
        self.settings.update(mailbox_subject="fixture-dot-subject", requests=[GRANT, GRANT])
        async with self.host():
            with self.assertRaisesRegex(PollError, "duplicate_t5_request"):
                await run(self.args)
        self.assertFalse((self.root / "posts").exists())

    @skipUnless(find_spec("fastmcp"), "requires the Decision Service environment")
    async def test_original_approval_ledger_from_pending_to_witnessed_reply(self):
        import httpx
        from decision_service.settings import Caller
        from decision_service.storage import Store
        from decision_service.v2_approvals import Approvals

        project = GRANT["project_id"]
        workspace = GRANT["workspace_id"]
        issue = GRANT["issue_id"]
        approver = GRANT["approver_id"]
        policy = SimpleNamespace(configured_pilots=(), pilot_request=None, workspace_id=workspace, approver_ids=[approver], write_enabled=True,
                                 workspace_slug="w", web_origin="https://example.invalid")
        settings = SimpleNamespace(approval_projects={project: policy}, timeout_seconds=1, callers={},
                                   github_oauth=None,
                                   workspace_registration_projects=lambda caller: {},
                                   workspace_audit_actor=lambda caller: False,
                                   workspace_override_actor=lambda caller: False,
                                   workspace_audit_granted=lambda *args, **kwargs: False)
        service = Approvals(Store(self.root / "approvals.db"), settings)
        owner = Caller(caller_scope="project-owner", project_ids=[project], bank_ids=[],
                       v2_grants={project: ["approval_open"]})
        witness = Caller(caller_scope=GRANT["attested_by"], project_ids=[project], bank_ids=[],
                         v2_grants={project: ["approval_read", "approval_attest"]})
        witness._oauth_client_id = "isolated-witness"
        routes = {
            f"/api/issues/{issue}": dict(id=issue, workspace_id=workspace, project_id=project),
            f"/api/issues/{issue}/comments": [dict(id=GRANT["parent_id"], issue_id=issue)],
            f"/api/workspaces/{workspace}/members": [dict(workspace_id=workspace, user_id=approver)],
        }

        def native_client(*args, **kwargs):
            transport = httpx.MockTransport(lambda req: httpx.Response(200, json=routes[req.url.path]))
            return httpx.Client(base_url="https://example.invalid", transport=transport)

        async def read(name, args):
            if name == "get_approval_connection":
                return service.approval_connection(witness)
            self.assertEqual(name, "get_approval_request")
            return service.get(witness, **args)

        with patch("decision_service.v2_approvals._native_client", native_client):
            async with self.host(read) as mailbox:
                await submit_request(mailbox, JOB, PAYLOAD)
                request = GRANT["request_id"]
                service.open(owner, project, request_id=request, issue_ref=GRANT["issue_ref"], scope=GRANT["scope"])
                self.assertEqual((await run(self.args))["jobs"][0]["reason"], "approval_pending")
                self.assertFalse((self.root / "posts").exists())
                # A separate fixture witness records a simulated explicit answer, outside the poll.
                receipt = service.record_reply(witness, project, request, decision="approved",
                                               approver_id=approver, reply_ref="fixture:dm:1")
                self.assertEqual(receipt["attested_by"], witness.caller_scope)
                result = (await run(self.args))["jobs"][0]
                self.assertEqual(result["phase"], "delivered", result)
                self.assertEqual(result["approval_ref"], request)
                self.assertEqual(result["version"], 1)
