import fcntl
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from t5_handoff.observe import digest, scan


class Monitor(unittest.TestCase):
    project, principal, approver, author = "p", "principal", "owner", "dot"

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.target = dict(instance_id="tencent", workspace_id="w", project_id="p", issue_id="i",
                           thread_id="root", parent_id="root", target_type="agent", target_id="lead")
        self.payload = dict(target=self.target, schema_version=1, sender="mac-work", recipient="cloud-dot",
                            report_route="task-mailbox:original-job", origin_task_id="i", request_id="r",
                            action="t5-receipt-check", version="v1", endpoint="accepted", scope="scope", issue_ref="ref")
        self.hash = digest(self.payload)
        self.results = []
        self.broken = False

    def mail(self, mode, key):
        if mode == "events":
            return dict(next_cursor=108, events=[] if key == "108" else [
                dict(cursor=108, event_type="JOB_PERSISTED", job_id="t5-j", data=dict(payload_hash=self.hash))])
        if self.broken:
            raise OSError()
        return dict(job=dict(job_id=key, payload_hash=self.hash, payload=self.payload,
                             status="REPORTED_COMPLETED", cancel_requested=False, latest_result_version=len(self.results)), results=self.results)

    def approval(self, request):
        signature = dict(handoff_id="actual", action="t5-receipt-check", version="v1",
                         next_step="仅归还本次签收回执，不做任何业务动作")
        return dict(**self.target, lead_type="agent", lead_id="lead", complete=True,
                    opened_by="multica-agent-lead", request_id=request, scope="scope", issue_ref="ref",
                    attested_by="g8-private-approval", approver_id="owner", decision="approved", status="approved",
                    comments=[dict(id="root", author_type="member", author_id="owner", parent_id=None,
                                   content="scope job_id=t5-j，request_id=r。"),
                              dict(id="s", parent_id="c", author_id="lead", author_type="agent", type="comment",
                                   content="audit-handoff-accepted " + json.dumps(signature))])

    def delivery(self, approval):
        return dict(author_id="dot", handoff_id="actual", comment_id="c")

    def test_reopen_without_events_and_preserve_confirmed_facts(self):
        self.broken = True
        self.assertEqual(scan(self.root, self)["stages"], {"review": 1})
        self.broken = False
        summary = scan(self.root, self)
        self.assertEqual((summary["events"], summary["stages"]), (0, {"signed": 1}))
        self.broken = True
        scan(self.root, self)
        with sqlite3.connect(self.root / "state.db") as db:
            stage, facts, error = db.execute("SELECT stage,facts,error FROM jobs").fetchone()
        self.assertEqual((stage, json.loads(facts)["handoff_id"], error), ("signed", "actual", "OSError"))

    def test_no_self_authorization(self):
        self.payload["scope"] = "changed"
        self.hash = digest(self.payload)
        self.assertEqual(scan(self.root, self)["stages"], {"review": 1})

    def test_lock(self):
        with (self.root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                scan(self.root, self)

    def test_result_bound_to_original_and_late_duplicate_flagged(self):
        body = dict(action="t5-receipt-check", version="v1", request_id="r", issue_id="i",
                    accepted_by="lead", handoff_id="actual", acceptance_comment_id="s", dispatch_comment_id="c",
                    source_job_payload_sha256=self.hash, schema_version=1, business_status="completed",
                    scope="T5 原线程签收验证，非业务验收")
        result = dict(job_id="t5-j", version=1, event_id="e", result=body, status="REPORTED_COMPLETED",
                      result_hash=digest(body))
        self.results.append(result)
        self.assertEqual(scan(self.root, self)["stages"], {"matched": 1})
        body["dispatch_comment_id"] = "other"
        result["result_hash"] = digest(body)
        self.assertEqual(scan(self.root, self)["stages"], {"review": 1})
        self.results.append(result)
        self.assertEqual(scan(self.root, self)["stages"], {"review": 1})

    def test_return_facts_after_write_and_do_not_reopen_matched_job(self):
        def finish(key, expected):
            return dict(stage="matched", version=1, event_id="event", result_hash="a" * 64)
        first = scan(self.root, self, process=finish)
        self.assertEqual(first["latest"]["event_id"], "event")
        self.assertEqual(first["attention"], [])
        calls = []
        other = scan(self.root, self, process=lambda *args: calls.append(args))
        self.assertEqual(calls, [])
        self.assertEqual(other["attention"], ["t5-j"])
        self.assertEqual(other["stages"], {"review": 1})
