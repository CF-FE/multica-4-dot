"""Exercise the managed worker against isolated original-route and journal doubles."""

from copy import deepcopy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import NAMESPACE_URL, UUID, uuid5

from t5_handoff.managed import (
    ACTION, BACKEND, CLOSED_JOB, CLOSED_ISSUE, COMPLETED, MAILBOX, NEXT_STEP, VERSION,
    _scope, request_claimed, run_one,
)
from t5_handoff.observe import Unverified, digest


def uid(n):
    return str(UUID(int=n))


JOB = "t5-isolated-receipt-check"
APPROVAL = "t5-isolated-approval"
PROJECT, ISSUE, WORKSPACE, PARENT, LEAD, APPROVER, AUTHOR, COMMENT, SIGNATURE, RUN = [uid(n) for n in range(1, 11)]


class Routes:
    project, approver, author, principal, mailbox_subject = PROJECT, APPROVER, AUTHOR, "github:42", "42"

    def __init__(self):
        self.target = dict(instance_id="tencent", workspace_id=WORKSPACE, project_id=PROJECT, issue_id=ISSUE,
                           thread_id=PARENT, parent_id=PARENT, target_type="agent", target_id=LEAD)
        self.payload = dict(schema_version=1, sender="mac-work", recipient="cloud-dot", target=self.target,
                            origin_task_id=ISSUE, report_route="task-mailbox:original-job", request_id=APPROVAL,
                            scope=_scope("CLOU-158"), action=ACTION, version=VERSION, endpoint="accepted",
                            issue_ref=f"https://multica.invalid/space/issues/{ISSUE}#comment-{PARENT}")
        self.record = dict(**{k: self.target[k] for k in ("instance_id", "workspace_id", "project_id",
                                                          "issue_id", "thread_id", "parent_id")},
                           lead_type="agent", lead_id=LEAD, identifier="CLOU-158", complete=True,
                           opened_by="multica-agent-" + LEAD, scope=self.payload["scope"],
                           issue_ref=self.payload["issue_ref"], request_id=APPROVAL,
                           approver_id=APPROVER, reply_ref="chatgpt:original-reference",
                           attested_by="g8-private-approval", attested_at="2026-12-09T03:42:00+00:00",
                           status="approved", decision="approved")
        self.comments = [dict(id=PARENT, issue_id=ISSUE, parent_id=None, author_type="member", author_id=APPROVER,
                              type="comment", deleted_at=None,
                              content=self.payload["scope"] + f"\n原信箱 job_id={JOB}，原请示 request_id={APPROVAL}。")]
        self.native_requests = []
        self.mailbox_reports = []
        self.results = []
        self.history = []
        self.claim = False
        self.cancelled = False
        self.sent = None
        self.delivery_available = True
        self.lose_native_ack = self.lose_mail_ack = self.lose_before_send = False

    def job(self, job_id):
        return dict(job_id=job_id, payload=deepcopy(self.payload), payload_hash=digest(self.payload),
                    status=COMPLETED if self.results else "PERSISTED",
                    cancel_requested=self.cancelled, latest_result_version=len(self.results))

    def mail(self, operation, job_id):
        assert operation == "job"
        return {"job": self.job(job_id), "results": deepcopy(self.results)}

    def approval(self, request):
        assert request == APPROVAL
        return {**deepcopy(self.record), "comments": deepcopy(self.comments)}

    def delivery(self, approval):
        if not self.delivery_available:
            raise RuntimeError("journal disposition unavailable")
        if self.sent:
            return dict(author_id=AUTHOR, comment_id=COMMENT, handoff_id=self.sent["request_id"])
        return None

    def claimed(self, args):
        return self.claim and self.sent == args

    def runs(self, approval):
        assert approval["signature_id"] == SIGNATURE
        return self.history

    def sign(self):
        self.comments.append(dict(id=SIGNATURE, issue_id=ISSUE, parent_id=COMMENT, author_type="agent",
                                  author_id=LEAD, type="comment", deleted_at=None,
                                  created_at="2026-12-09T03:44:00Z",
                                  content="audit-handoff-accepted " + json.dumps(dict(
                                      handoff_id=self.sent["request_id"], action=ACTION,
                                      version=VERSION, next_step=NEXT_STEP))))
        self.history = [dict(id=RUN, issue_id=ISSUE, workspace_id=WORKSPACE, project_id=PROJECT,
                             agent_id=LEAD, trigger_comment_id=COMMENT, status="completed",
                             started_at="2026-12-09T03:43:55Z", completed_at="2026-12-09T03:44:05Z")]

    def call(self, service, name, args):
        if service == BACKEND:
            assert name == "reply_issue_thread"
            self.native_requests.append(deepcopy(args))
            if self.lose_before_send:
                raise TimeoutError
            self.sent, self.claim = deepcopy(args), True
            handoff = args["request_id"]
            key = uuid5(NAMESPACE_URL, f"multica-audit:tencent:{WORKSPACE}:{self.principal}:{handoff}")
            body = f"[@审计接手人](mention://agent/{LEAD})\n`audit-handoff:{handoff}:{key}`\n\n{args['content']}"
            self.comments.append(dict(id=COMMENT, issue_id=ISSUE, parent_id=PARENT, author_id=AUTHOR,
                                      author_type="member", type="comment", deleted_at=None,
                                      content=body, created_at="2026-12-09T03:43:52Z"))
            if self.lose_native_ack:
                raise TimeoutError
            return {**{k: args[k] for k in ("instance_id", "workspace_id", "project_id", "issue_id", "request_id")},
                    "status": "confirmed",
                    "receipt": dict(comment_id=COMMENT, author_id=AUTHOR, author_type="member", target_id=LEAD,
                                    target_type="agent", parent_id=PARENT, thread_id=PARENT)}
        assert service == MAILBOX
        if name == "whoami":
            return dict(service="task-mailbox", subject=self.mailbox_subject)
        if name == "get_job":
            return self.job(args["job_id"])
        if name == "publish_result":
            self.mailbox_reports.append(deepcopy(args))
            if not self.results:
                self.results.append({**deepcopy(args), "version": 1, "result_hash": digest(args["result"])})
            if self.lose_mail_ack:
                raise TimeoutError
            return deepcopy(self.results[0])
        assert name == "get_result" and args["job_id"] == JOB and args["version"] == 1
        return deepcopy(self.results[0])


class Managed(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = Routes()

    def run_job(self, *, job_id=JOB, mode="managed"):
        return run_one(self.root, self.source, job_id, digest(self.source.payload), self.source.call, mode)

    def test_one_native_post_and_result_after_both_acks_are_lost(self):
        self.source.lose_native_ack = True
        with self.assertRaises(TimeoutError):
            self.run_job()
        self.source.delivery_available = False
        self.assertEqual(self.run_job()["stage"], "delivered")
        self.source.sign()
        self.source.lose_mail_ack = True
        with self.assertRaises(TimeoutError):
            self.run_job(mode="drain")
        recovered = self.run_job(mode="drain")
        self.assertEqual(recovered["stage"], "matched")
        self.assertEqual(recovered["event_id"], self.source.results[0]["event_id"])
        self.assertEqual(self.source.results[0]["result"]["multica_run_id"], RUN)
        self.assertEqual(len(self.source.native_requests), 1)
        self.assertEqual(len(self.source.mailbox_reports), 1)
        self.assertEqual(len(self.source.results), 1)

    def test_no_retry_when_original_gateway_claim_is_absent(self):
        self.source.lose_before_send = True
        with self.assertRaises(TimeoutError):
            self.run_job()
        self.assertEqual(self.run_job()["stage"], "delivery_unconfirmed")
        self.assertEqual(len(self.source.native_requests), 1)
        self.assertFalse(self.source.mailbox_reports)

    def test_fresh_process_reopens_intent_after_crash_between_post_and_response(self):
        child = """
from test_t5_managed import *

class RoutesAndCrash(Routes):
    def call(self, service, name, args):
        result = super().call(service, name, args)
        if service == BACKEND:
            root.joinpath("native.json").write_text(json.dumps({"sent": self.sent, "comments": self.comments}))
            os._exit(86)
        return result

root = Path(sys.argv[1])
source = RoutesAndCrash()
run_one(root, source, JOB, digest(source.payload), source.call, "managed")
"""
        env = {**os.environ, "PYTHONPATH": os.pathsep.join((*sys.path, str(Path(__file__).parent)))}
        response = subprocess.run([sys.executable, "-B", "-c", child, str(self.root)], env=env, timeout=10)
        self.assertEqual(response.returncode, 86)
        original = json.loads((self.root / "native.json").read_text())
        self.source.sent = original["sent"]
        self.source.comments = original["comments"]
        self.source.claim, self.source.delivery_available = True, False
        self.source.sign()
        outcome = self.run_job()
        self.assertEqual(outcome["stage"], "matched")
        self.assertEqual(outcome["handoff_id"], original["sent"]["request_id"])
        self.assertEqual(self.source.native_requests, [])
        self.assertEqual(len(self.source.mailbox_reports), 1)

    def test_drain_leaves_approved_undelivered_job_untouched(self):
        self.assertEqual(self.run_job(mode="drain")["stage"], "stopped")
        self.assertFalse(self.source.native_requests)

    def test_scope_must_authorize_this_exact_action_and_version(self):
        self.source.payload["scope"] = self.source.record["scope"] = "可测试任何动作"
        self.source.comments[0]["content"] = f"可测试任何动作\n原信箱 job_id={JOB}，原请示 request_id={APPROVAL}。"
        with self.assertRaisesRegex(Unverified, "scope_not_receipt_check"):
            self.run_job()
        self.assertFalse(self.source.native_requests)

    def test_unmatched_prior_mention_holds_new_delivery(self):
        self.source.comments.append(dict(parent_id=PARENT, id=COMMENT, content=f"mention://agent/{LEAD}"))
        with self.assertRaisesRegex(Unverified, "possible_prior_delivery"):
            self.run_job()
        self.assertFalse(self.source.native_requests)

    def test_completed_run_must_match_signature_target_and_trigger(self):
        self.assertEqual(self.run_job()["stage"], "delivered")
        self.source.sign()
        self.source.history[0]["trigger_comment_id"] = PARENT
        with self.assertRaisesRegex(Unverified, "run_not_proven"):
            self.run_job()
        self.assertFalse(self.source.mailbox_reports)

    def test_no_write_under_original_or_renamed_closed_job(self):
        with self.assertRaisesRegex(Unverified, "closed_or_unmanaged"):
            self.run_job(job_id=CLOSED_JOB)
        self.source.record["issue_id"] = CLOSED_ISSUE
        with self.assertRaisesRegex(Unverified, "closed_pilot_job"):
            self.run_job()
        self.assertFalse(self.source.native_requests)

    def test_late_report_of_another_writer_raises_without_overwriting(self):
        self.assertEqual(self.run_job()["stage"], "delivered")
        self.source.sign()
        final = self.run_job()
        self.source.results[0]["event_id"] = "other-writer-used-separate-id"
        with self.assertRaisesRegex(Unverified, "mailbox_result_conflict"):
            self.run_job()
        self.assertEqual(len(self.source.mailbox_reports), 1)
        self.assertEqual(final["version"], 1)

    def test_read_only_claim_requires_exact_backend_principal_and_fingerprint(self):
        from multica_backend.action_journal import ActionConflict, ActionJournal
        self.run_job()
        args = self.source.native_requests[0]
        db = self.root / "actions.sqlite3"
        journal = ActionJournal(db)
        fingerprint = ActionJournal.fingerprint("tencent", "reply_issue_thread",
                                                {k: v for k, v in args.items() if k not in ("instance_id", "request_id")})
        journal.claim(self.source.principal, args["request_id"], fingerprint)
        self.assertTrue(request_claimed(args, self.source.principal, state_path=db))
        self.assertFalse(request_claimed(args, "github:999", state_path=db))
        with self.assertRaises(ActionConflict):
            request_claimed({**args, "content": "changed"}, self.source.principal, state_path=db)
        with sqlite3.connect(db) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM native_operation_requests").fetchone(), (1,))
