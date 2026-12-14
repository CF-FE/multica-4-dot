import fcntl
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from t5_handoff.managed import CLOSED_JOB
from t5_handoff.observe import digest
from t5_handoff.sweep import sweep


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
        self.job_reads = 0

    def mail(self, mode, key, *, project_hint=None):
        if mode == "events":
            return dict(next_cursor=108, has_more=False, events=[] if key == "108" else [
                dict(cursor=108, event_type="JOB_PERSISTED", job_id=CLOSED_JOB, data=dict(payload_hash=self.hash))])
        self.assertEqual(key, CLOSED_JOB)
        self.assertIn(project_hint, (None, self.project))
        self.job_reads += 1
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
                                   content=f"scope job_id={CLOSED_JOB}，request_id=r。"),
                              dict(id="s", parent_id="c", author_id="lead", author_type="agent", type="comment",
                                   content="audit-handoff-accepted " + json.dumps(signature))])

    def delivery(self, approval):
        return dict(author_id="dot", handoff_id="actual", comment_id="c")

    def check(self, now):
        connections = []

        def writes(*args):
            connections.append(args)
            raise AssertionError("historical reconciliation attempted to connect a writer")

        summary = sweep(self.root, {}, {self.project: self}.__getitem__, self, writes, self.root, now=now)
        self.assertEqual(connections, [])
        return summary

    def test_no_self_authorization(self):
        self.payload["scope"] = "changed"
        self.hash = digest(self.payload)
        self.assertEqual(self.check(10)["stages"], {"review": 1})

    def test_lock(self):
        with (self.root / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.check(10)

    def save_result(self):
        body = dict(action="t5-receipt-check", version="v1", request_id="r", issue_id="i",
                    accepted_by="lead", handoff_id="actual", acceptance_comment_id="s", dispatch_comment_id="c",
                    source_job_payload_sha256=self.hash, schema_version=1, business_status="completed",
                    scope="T5 原线程签收验证，非业务验收")
        result = dict(job_id=CLOSED_JOB, version=1, event_id="e", result=body, status="REPORTED_COMPLETED",
                      result_hash=digest(body))
        self.results.append(result)
        return result

    def test_reopen_without_events_and_preserve_confirmed_facts(self):
        result = self.save_result()
        with sqlite3.connect(self.root / "state.db") as db:
            db.execute("""CREATE TABLE jobs(id TEXT PRIMARY KEY, hash TEXT NOT NULL,
                             facts TEXT DEFAULT '{}', stage TEXT, error TEXT)""")
            old = dict(request_id="r", version=0, handoff_id="actual", comment_id="c", signature_id="s")
            db.execute("INSERT INTO jobs VALUES(?,?,?,'signed',NULL)", (CLOSED_JOB, self.hash, json.dumps(old)))
            db.execute("PRAGMA user_version=108")
        self.broken = True
        self.assertEqual(self.check(10)["stages"], {"review": 1})
        with sqlite3.connect(self.root / "state.db") as db:
            stage, facts, error = db.execute("SELECT stage,facts,error FROM jobs").fetchone()
        self.assertEqual((stage, json.loads(facts), error), ("signed", old, "OSError"))
        self.broken = False
        summary = self.check(310)
        self.assertEqual((summary["events"], summary["stages"]), (0, {"matched": 1}))
        self.assertEqual(summary["latest"], dict(job_id=CLOSED_JOB, version=1, event_id="e",
                                                 result_hash=result["result_hash"]))

    def test_result_bound_to_original_and_late_duplicate_flagged(self):
        result = self.save_result()
        self.assertEqual(self.check(10)["stages"], {"matched": 1})
        self.assertEqual(self.check(20)["attention"], [])
        self.assertEqual(self.job_reads, 1)
        body = result["result"]
        body["dispatch_comment_id"] = "other"
        result["result_hash"] = digest(body)
        self.assertEqual(self.check(86410)["stages"], {"review": 1})
        body["dispatch_comment_id"] = "c"
        result["result_hash"] = digest(body)
        self.results.append(dict(result, version=2, event_id="late"))
        self.assertEqual(self.check(86710)["stages"], {"review": 1})
