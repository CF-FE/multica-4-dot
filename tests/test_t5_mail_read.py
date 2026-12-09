"""Exercise the T5 mailbox reader against the original SQLite wire contract."""

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

sys.path.append(str(Path(__file__).resolve().parents[2] / "task-mailbox-mcp"))

from mailbox_store import Store
from t5_handoff.mail_read import list_events, read_mailbox, read_transaction


class MailReadTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(root / "mailbox.sqlite3")
        self.enterContext(patch.dict(os.environ, {
            "TASK_MAILBOX_STORAGE_ENGINE": "sqlite",
            "TASK_MAILBOX_DATA_DIR": str(root),
        }))

    def submit(self, job_id, recipient):
        payload = dict(schema_version=1, origin_task_id="issue-1", sender="project-owner",
                       recipient=recipient, report_route="task-mailbox:original-job",
                       target={"issue_id": "issue-1"}, content="验收项目回执")
        wire = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return self.store.submit_job(job_id, payload, hashlib.sha256(wire.encode()).hexdigest())

    def test_reads_original_job_all_versions_and_paginates_cloud_dot(self):
        self.submit("other-job", "different-dot")
        self.submit("t5-job", "cloud-dot")
        self.assertEqual(read_mailbox("t5-job"), {
            "job": self.store.get_job("t5-job"), "results": [],
        })
        first = self.store.publish_result("t5-job", "delivery-1", "UNKNOWN", {"phase": "delivered"})
        second = self.store.publish_result("t5-job", "acceptance-1", "REPORTED_COMPLETED",
                                           {"phase": "accepted"})
        self.assertEqual(read_mailbox("t5-job"), {
            "job": self.store.get_job("t5-job"), "results": [first, second],
        })
        page = list_events(0, limit=1)
        self.assertEqual(page, self.store.list_events(0, limit=1, recipient="cloud-dot"))
        self.assertEqual(list_events(page["next_cursor"]),
                         self.store.list_events(page["next_cursor"], recipient="cloud-dot"))

    def test_rejects_another_recipient_and_database_writes(self):
        self.submit("other-job", "different-dot")
        with self.assertRaises(KeyError):
            read_mailbox("other-job")
        with self.assertRaises(ValueError):
            list_events(recipient=None)
        with read_transaction() as connection:
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                connection.execute("DELETE FROM jobs")
        self.assertEqual(self.store.get_job("other-job")["status"], "PERSISTED")

    def test_missing_database_is_never_initialized(self):
        with TemporaryDirectory() as empty, patch.dict(os.environ, {"TASK_MAILBOX_DATA_DIR": empty}):
            with self.assertRaises(sqlite3.OperationalError):
                read_mailbox("t5-job")
            self.assertEqual(list(Path(empty).iterdir()), [])
