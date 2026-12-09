"""Loopback Dot host for the candidate entry point and its recovery tests."""

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(path) for path in (REPO / "mcp", REPO / "mcp/tests", REPO.parent / "task-mailbox-mcp",
                                      REPO.parent / "decision-service/src", REPO / "tests")]

from decision_service.dot_poll import PollError
from decision_service.storage import canonical, digest
from mailbox_store import Store
from test_audit_thread import ACCEPTED, AGENT, COMMENT, ISSUE, NOTE_PATH, PROJECT, ROOT, ROOT_PATH, USER, WS, fixture, row
from test_native_operations import OTHER, project_row
from t5_handoff.worker import scan_once


JOB = "fixture-t5-approval-1"
PAYLOAD = dict(schema_version=1, origin_task_id=ISSUE, sender="fixture-owner",
               recipient="fixture-dot", report_route="original-job",
               target={"issue": ISSUE}, content="请跟进一项已经核证的隔离请示")
GRANT = dict(job_id=JOB, payload_hash=digest(PAYLOAD), project_id=PROJECT,
             request_id="fixture-already-approved-1", issue_ref=f"https://example.invalid/w/issues/{ISSUE}#comment-{ROOT}",
             scope="隔离样本，核对 v3，限一次", action="核对", version="v3", approver_id=OTHER,
             attested_by="fixture-g8", instance_id="fixture", workspace_id=WS, issue_id=ISSUE,
             thread_id=ROOT, parent_id=ROOT, target_type="agent", target_id=AGENT, active=True, endpoint="accepted")
APPROVAL = {key: GRANT[key] for key in ("project_id", "request_id", "issue_ref", "scope", "approver_id", "attested_by")}
APPROVAL.update(status="approved", decision="approved", reply_ref="fixture:conversation:1",
                attested_at="2026-12-01T10:00:00Z")


@asynccontextmanager
async def isolated(state, *, grant=GRANT, approval=APPROVAL, lead=AGENT, fault=None, audit=None):
    """Only the test host provides fault injection, native HTTP and a seeded mailbox."""
    directory = state.parent
    path = directory / "native.json"
    store = Store(directory / "mailbox.db")
    store.submit_job(JOB, PAYLOAD, digest(PAYLOAD))
    comments = json.loads(path.read_text()) if path.exists() else [row(ROOT, None)]
    fault = fault or os.getenv("T5_FIXTURE_FAULT")

    def deliver(body):
        saved = row(COMMENT, body["parent_id"], content=body["content"])
        comments.append(saved)
        path.write_text(canonical(comments))
        with (directory / "posts").open("a") as log:
            log.write(COMMENT + "\n")
        if fault != "disconnect":
            return saved

    routes = {("GET", ROOT_PATH): comments, ("POST", NOTE_PATH): deliver,
              ("GET", "/api/projects?limit=100&offset=0"): {
                  "projects": [project_row(lead_type="agent", lead_id=lead)], "total": 1, "has_more": False}}
    with fixture(routes) as (adapter, _, _):
        backend = adapter(state_path=directory / "gateway.db")

        async def multica(name, args):
            assert args["instance_id"] == "fixture"
            if fault == "incomplete" and name == "read_issue_thread":
                return {"complete": False}
            native = {k: v for k, v in args.items() if k != "instance_id"}
            return backend.call("dot", name, native)

        async def mailbox(name, args):
            if name == "whoami":
                return {"service": "task-mailbox", "subject": "fixture-dot-subject"}
            if name == "publish_result" and fault == "before_publish":
                os._exit(73)
            value = getattr(store, name)(**args)
            if name == "publish_result" and fault == "after_publish":
                os._exit(74)
            return value

        async def decision(name, args):
            if name == "get_v2_audit":
                assert args == {"project_id": PROJECT, "audit_id": audit["audit_id"]}
                return audit
            if name == "get_approval_connection":
                return dict(connection_type="confidential_oauth", caller_scope="fixture-g8",
                            project_id=PROJECT, permissions=["approval_attest", "approval_read"])
            assert name == "get_approval_request"
            assert args == {"project_id": PROJECT, "request_id": GRANT["request_id"]}
            return approval

        async def resolve(job):
            return grant if job["job_id"] == JOB else None

        yield dict(recipient="fixture-dot", principal="dot", member_id=USER, mailbox=mailbox,
                   decision=decision, multica=multica, resolve=resolve)


class WorkerTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.state = self.root / "dot.db"
        self.native = self.root / "native.json"
        self.store = Store(self.root / "mailbox.db")

    def sweep(self, *, stop_new=False, **kwargs):
        async def run():
            async with isolated(self.state, **kwargs) as host:
                report = await scan_once(self.state, **host, stop_new=stop_new)
                self.assertIsNone(report["scan_error"])
                return report["jobs"]
        return asyncio.run(run())

    def cli(self, fault="", expected=0):
        command = [sys.executable, "-B", "-m", "t5_handoff", "--factory", "test_t5_worker:isolated",
                   "--state", str(self.state)]
        env = dict(os.environ, T5_FIXTURE_FAULT=fault, PYTHONPATH=os.pathsep.join(sys.path))
        proc = subprocess.run(command, capture_output=True, text=True, env=env, timeout=15)
        self.assertEqual(proc.returncode, expected, proc.stderr + proc.stdout)
        if not expected:
            return json.loads(proc.stdout)

    def test_process_crash_then_lost_result_ack_and_repeat(self):
        self.cli("before_publish", 73)
        self.assertEqual(self.store.get_job(JOB)["latest_result_version"], 0)
        with sqlite3.connect(self.state) as db:
            self.assertEqual(db.execute("SELECT cursor FROM t5_cursor").fetchone()[0], 1)
            intent, receipt, progress = map(json.loads, db.execute(
                "SELECT intent,receipt,progress FROM t5_jobs").fetchone())
        self.assertEqual(receipt["comment_id"], COMMENT)
        self.assertEqual(intent["args"]["request_id"], progress["result"]["handoff_id"])
        self.cli("after_publish", 74)
        result = self.store.get_result(JOB, 1)
        for _ in range(2):
            report = self.cli()["jobs"][0]
            self.assertEqual((report["phase"], report["comment_id"], report["next_owner"]),
                             ("delivered", COMMENT, AGENT))
            self.assertEqual(report["event_id"], result["event_id"])
            self.assertEqual(report["result_hash"], result["result_hash"])
        self.assertEqual(self.store.get_job(JOB)["latest_result_version"], 1)
        self.assertEqual((self.root / "posts").read_text().splitlines(), [COMMENT])
        self.assertEqual(len(json.loads(self.native.read_text())), 2)

    def test_gateway_unknown_and_stop_new_reconcile_without_another_post(self):
        self.assertEqual(self.sweep(fault="disconnect")[0]["phase"], "pending")
        self.assertEqual(self.sweep(stop_new=True, grant=None, lead=OTHER)[0]["comment_id"], COMMENT)
        self.assertEqual((self.root / "posts").read_text().splitlines(), [COMMENT])

    def test_missing_ambiguous_or_wrong_original_cannot_confirm(self):
        self.sweep(fault="disconnect")
        root, saved = json.loads(self.native.read_text())
        key = saved["content"].splitlines()[1].split(":")[-1].rstrip("`")
        for replies in ([], [dict(saved, author_id=OTHER)], [dict(saved, content="ordinary")],
                        [dict(saved, content=saved["content"].replace(key, OTHER))],
                        [dict(saved, content=saved["content"].replace(AGENT, OTHER))],
                        [saved, dict(saved, id=OTHER)]):
            self.native.write_text(canonical([root, *replies]))
            self.assertEqual(self.sweep()[0]["phase"], "pending")
        self.assertEqual(self.store.get_job(JOB)["latest_result_version"], 0)
        self.assertEqual((self.root / "posts").read_text().splitlines(), [COMMENT])

    def test_audit_reuses_original_handoff_and_requires_exact_grant(self):
        body = "既有投递，核对样本 v3。" + canonical(APPROVAL)
        handoff = dict(handoff_id=OTHER, thread=dict(instance_id="fixture", workspace_id=WS,
                       project_id=PROJECT, issue_id=ISSUE, parent_comment_id=ROOT),
                       sender=dict(kind="member", id=USER), target=dict(kind="agent", id=AGENT),
                       action_id=GRANT["action"], action_version=GRANT["version"], body=body,
                       status="prepared", delivery=None)
        audit = dict(audit_id="audit-1", project_id=PROJECT, assigned_to="fixture-g8",
                     active_handoff_id=OTHER, handoffs=[handoff])
        grant = dict(GRANT, audit_id="audit-1")
        self.assertEqual(self.sweep(grant=grant, audit=audit)[0]["reason"], "audit_binding_conflict")
        self.assertFalse(self.native.exists())
        grant["audit_body_digest"] = digest([APPROVAL, body])
        self.assertEqual(self.sweep(grant=grant, audit=audit)[0]["handoff_id"], OTHER)
        self.assertTrue(json.loads(self.native.read_text())[-1]["content"].endswith(body))

    def test_pagination_commits_only_complete_pages(self):
        async def run():
            async with isolated(self.state) as host:
                original = host["mailbox"]
                cursors = []

                async def paged(name, args):
                    if name != "list_events":
                        return await original(name, args)
                    cursors.append(args["cursor"])
                    if args["cursor"] == 0:
                        return dict(await original(name, args), has_more=True)
                    return {"events": [], "has_more": True, "next_cursor": 2}

                report = await scan_once(self.state, **dict(host, mailbox=paged))
                self.assertEqual(cursors, [0, 1])
                self.assertEqual((report["cursor"], report["scan_error"]), (1, "invalid_event_page"))
                self.assertEqual(report["jobs"][0]["phase"], "delivered")
        asyncio.run(run())
        self.assertEqual(self.sweep()[0]["version"], 1)

    def test_unverified_or_stopped_never_delivers_then_pending_job_recovers(self):
        for changes in ({"status": "pending"}, {"scope": "other"}, {"attested_by": "shared"},
                        {"reply_ref": ""}, {"approver_id": USER}, {"decision": "declined"}):
            self.assertEqual(self.sweep(approval={**APPROVAL, **changes})[0]["phase"], "pending")
        for kwargs in ({"stop_new": True}, {"lead": OTHER}, {"fault": "incomplete"},
                       {"grant": dict(GRANT, active=False)}, {"grant": dict(GRANT, parent_id=OTHER)}):
            self.assertEqual(self.sweep(**kwargs)[0]["phase"], "pending")
        self.assertFalse(self.native.exists())
        self.assertEqual(self.sweep()[0]["phase"], "delivered")

    def test_decline_is_feedback_only(self):
        result = self.sweep(approval=dict(APPROVAL, status="declined", decision="declined"))[0]
        self.assertEqual(result["phase"], "declined")
        content = json.loads(self.native.read_text())[1]["content"]
        self.assertIn("请勿执行", content)
        self.assertNotIn("audit-handoff-accepted", content)
        self.assertEqual(self.sweep(), [])

    def test_recover_existing_stage_without_derived_request_hash(self):
        sent = self.sweep()[0]
        with sqlite3.connect(self.state) as db:
            progress = json.loads(db.execute("SELECT progress FROM t5_jobs").fetchone()[0])
            del progress["request_hash"]
            db.execute("UPDATE t5_jobs SET progress=?", (canonical(progress),))
        self.assertEqual(self.sweep()[0], sent)
        self.assertEqual(self.store.get_job(JOB)["latest_result_version"], 1)

    def test_revoke_after_thread_read_prevents_first_post(self):
        async def run():
            async with isolated(self.state) as host:
                grants = iter([GRANT, None])

                async def revoke(job):
                    return next(grants)

                result = await scan_once(self.state, **dict(host, resolve=revoke))
                self.assertEqual(result["jobs"][0]["reason"], "grant_changed_before_delivery")
        asyncio.run(run())
        self.assertFalse(self.native.exists())
        self.assertEqual(self.sweep()[0]["phase"], "delivered")

    def test_acknowledgement_requires_native_target_and_direct_parent(self):
        sent = self.sweep()[0]
        comments = json.loads(self.native.read_text())
        ack = row(ACCEPTED, COMMENT, author_type="agent", author_id=AGENT,
                  content="audit-handoff-accepted " + canonical(dict(
                      handoff_id=sent["handoff_id"], action="核对", version="v3", next_step="核对原件")))
        for bad in (dict(ack, author_id=OTHER), dict(ack, parent_id=ROOT)):
            self.native.write_text(canonical(comments + [bad]))
            self.assertEqual(self.sweep()[0]["phase"], "delivered")
        self.native.write_text(canonical(comments + [ack]))
        self.assertEqual(self.sweep(lead=OTHER)[0]["reason"], "lead_changed")
        self.assertEqual(self.store.get_job(JOB)["latest_result_version"], 1)
        result = self.sweep()[0]
        self.assertEqual((result["phase"], result["accepted_comment_id"], result["version"]),
                         ("accepted", ACCEPTED, 2))
        self.assertEqual(self.sweep(), [])

    def test_changed_principal_rejected_and_incomplete_scan_still_recovers(self):
        self.sweep(fault="disconnect")

        async def run():
            async with isolated(self.state) as host:
                with self.assertRaisesRegex(PollError, "dot_identity_changed"):
                    await scan_once(self.state, **dict(host, principal="another"))
                original = host["mailbox"]

                async def unavailable(name, args):
                    if name == "list_events":
                        raise TimeoutError
                    return await original(name, args)

                result = await scan_once(self.state, **dict(host, mailbox=unavailable))
                self.assertEqual(result["scan_error"], "incomplete_event_scan")
                self.assertEqual(result["jobs"][0]["phase"], "delivered")
        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
