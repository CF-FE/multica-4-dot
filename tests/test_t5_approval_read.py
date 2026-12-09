"""Verify the T5 approval reader against native GET and readonly SQLite fixtures."""

from contextlib import closing
from importlib.util import find_spec
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO / "mcp"), str(REPO.parent / "decision-service/src")]

PROJECT = "00000000-0000-0000-0000-000000000001"
WORKSPACE = "00000000-0000-0000-0000-000000000002"
ISSUE = "00000000-0000-0000-0000-000000000003"
LEAD = "00000000-0000-0000-0000-000000000004"
ROOT = "00000000-0000-0000-0000-000000000005"
PARENT = "00000000-0000-0000-0000-000000000006"
DELIVERY = "00000000-0000-0000-0000-000000000007"
ACCEPTANCE = "00000000-0000-0000-0000-000000000008"
APPROVER = "00000000-0000-0000-0000-000000000009"
SENDER = "00000000-0000-0000-0000-000000000010"
REQUEST = "t5-fixture"
TIME = "2026-12-09T03:42:41Z"


@skipUnless(find_spec("pydantic_settings") and find_spec("fastmcp"),
            "requires the Decision Service runtime")
class ApprovalReader(TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.db = directory / "approval.db"
        self.config = directory / "authority.json"
        token = directory / "existing-credential"
        token.write_text("fixture-token")
        policy = dict(web_origin="https://fixture.invalid", api_origin="https://fixture.invalid",
                      workspace_id=WORKSPACE, workspace_slug="demo", token_file=str(token),
                      approver_ids=[APPROVER], write_enabled=True)
        self.config.write_text(json.dumps(dict(db_path=str(self.db), approval_projects={PROJECT: policy})))
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("""CREATE TABLE v2_approval_requests (
                request_id, project_id, issue_ref, issue_id, scope, opened_by, opened_at,
                decision, approver_id, reply_ref, attested_by, attested_at)""")
            db.execute("INSERT INTO v2_approval_requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (
                REQUEST, PROJECT, f"https://fixture.invalid/demo/issues/{ISSUE}#comment-{PARENT}",
                ISSUE, "只读回程验收，v1", "fixture-project-lead", TIME, "approved",
                APPROVER, "fixture:witness:reply", "g8-fixture", TIME,
            ))
        self.routes = {
            f"/api/projects/{PROJECT}": dict(id=PROJECT, workspace_id=WORKSPACE, lead_type="agent", lead_id=LEAD),
            f"/api/issues/{ISSUE}": dict(id=ISSUE, workspace_id=WORKSPACE, project_id=PROJECT,
                                        identifier="FIX-7"),
            f"/api/workspaces/{WORKSPACE}/members": [dict(workspace_id=WORKSPACE, user_id=APPROVER)],
            f"/api/issues/{ISSUE}/comments": [
                self.comment(ROOT, None, APPROVER),
                self.comment(PARENT, ROOT, APPROVER),
                self.comment(DELIVERY, PARENT, SENDER, content="原下发"),
                self.comment(ACCEPTANCE, DELIVERY, LEAD, author_type="agent", content="原签收"),
            ],
        }
        self.seen = []
        self.thread_headers = {}

    def comment(self, comment, parent, author, *, author_type="member", content="原件"):
        return dict(id=comment, issue_id=ISSUE, parent_id=parent, author_id=author, author_type=author_type,
                    type="comment", content=content, created_at=TIME, updated_at=TIME, deleted_at=None,
                    revision=1)

    def read(self, project=PROJECT):
        import httpx
        from t5_handoff.approval_read import read_approval

        def mock_http(request):
            self.seen.append((request.method, request.url.path))
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.headers["X-Workspace-ID"], WORKSPACE)
            headers = {}
            if request.url.path.endswith("/comments"):
                self.assertEqual(dict(request.url.params), {"thread": PARENT, "tail": "50"})
                headers = self.thread_headers
            return httpx.Response(200, json=self.routes[request.url.path], headers=headers)

        with patch("decision_service.v2_approvals.httpx.Client",
                   return_value=httpx.Client(transport=httpx.MockTransport(mock_http),
                                            base_url="https://fixture.invalid",
                                            headers={"X-Workspace-ID": WORKSPACE})):
            return read_approval(project, REQUEST, config_path=self.config)

    def test_exact_receipt_and_nested_thread_use_existing_validators(self):
        before = self.db.read_bytes()
        row = self.read()
        self.assertEqual(before, self.db.read_bytes())
        self.assertEqual((row["project_id"], row["status"], row["decision"], row["scope"], row["attested_by"]),
                         (PROJECT, "approved", "approved", "只读回程验收，v1", "g8-fixture"))
        self.assertEqual((row["instance_id"], row["thread_id"], row["parent_id"], row["lead_id"], row["complete"]),
                         ("tencent", ROOT, PARENT, LEAD, True))
        self.assertEqual(row["comments"][2]["id"], DELIVERY)
        self.assertEqual(row["comments"][3]["author_id"], LEAD)

    def test_partial_thread_and_wrong_project_hold_approval(self):
        from t5_handoff.approval_read import ApprovalReadError

        self.thread_headers = {"X-Comments-Truncated": "true"}
        with self.assertRaisesRegex(ApprovalReadError, "^incomplete_thread$"):
            self.read()
        self.routes[f"/api/issues/{ISSUE}"]["project_id"] = WORKSPACE
        with self.assertRaisesRegex(ApprovalReadError, "^approval_origin_unverified$"):
            self.read()
        with self.assertRaisesRegex(ApprovalReadError, "^approval_project_unavailable$"):
            self.read(WORKSPACE)

    def test_original_short_issue_identifier_resolves_to_same_card(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE v2_approval_requests SET issue_ref = ?",
                       (f"https://fixture.invalid/demo/issues/FIX-7#comment-{PARENT}",))
        receipt = self.read()
        self.assertEqual((receipt["identifier"], receipt["issue_id"]), ("FIX-7", ISSUE))

    def test_missing_sqlite_file_remains_missing(self):
        from t5_handoff.approval_read import ApprovalReadError

        self.db.unlink()
        with self.assertRaisesRegex(ApprovalReadError, "^approval_ledger_unavailable$"):
            self.read()
        self.assertFalse(self.db.exists())
        self.assertEqual(self.seen, [])
