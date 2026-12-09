import copy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import NAMESPACE_URL, UUID, uuid5

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mcp"))

from multica_backend.action_journal import ActionJournal
from t5_handoff.gateway_read import DeliveryUnverified, read_delivery


def _id(number):
    return str(UUID(int=number))


class GatewayReadTest(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(TemporaryDirectory())
        self.path = Path(folder) / "gateway.sqlite3"
        self.principal = "github:1234"
        self.approval = dict(
            status="approved", decision="approved", request_id="approval-1",
            scope="指定一次签收", reply_ref="chatgpt:isolated:reply", instance_id="fixture",
            attested_at="2026-12-09T03:40:06.122Z",
            project_id=_id(1), workspace_id=_id(2), issue_id=_id(3), thread_id=_id(4),
            issue_ref=f"http://fixture.invalid/test/issues/{_id(3)}#comment-{_id(4)}",
            lead_type="agent", lead_id=_id(5), complete=True, gateway_principal=self.principal,
        )
        self.handoff = _id(7)
        self.body = 'approval-1 已核证为 approved。chatgpt:isolated:reply。指定一次签收。'
        key = uuid5(NAMESPACE_URL, f"multica-audit:fixture:{_id(2)}:{self.principal}:{self.handoff}")
        parent = dict(id=_id(4), issue_id=_id(3), type="comment", parent_id=None)
        self.comment = dict(id=_id(6), issue_id=_id(3), type="comment", parent_id=_id(4),
                            author_type="member", author_id=_id(8), revision=1, deleted_at=None,
                            created_at="2026-12-09T03:41:06Z",
                            content=(f"[@审计接手人](mention://agent/{_id(5)})\n"
                                     f"`audit-handoff:{self.handoff}:{key}`\n\n{self.body}"))
        self.approval["comments"] = [parent, self.comment]
        self.receipt = dict(status="confirmed", receipt=dict(
            thread_id=_id(4), parent_id=_id(4), comment_id=_id(6), author_id=_id(8),
            author_type="member", target_type="agent", target_id=_id(5), comment_revision=1,
        ))
        journal = ActionJournal(self.path)
        arguments = dict(workspace_id=_id(2), project_id=_id(1), issue_id=_id(3), thread_id=_id(4),
                         parent_id=_id(4), target_type="agent", target_id=_id(5), content=self.body)
        self.footprint = journal.fingerprint("fixture", "reply_issue_thread", arguments)
        self.journal = journal

    def save_receipt(self):
        self.journal.claim(self.principal, self.handoff, self.footprint)
        self.journal.confirm(self.principal, self.handoff, self.footprint, self.receipt)

    def test_reads_confirmed_receipt_without_mutating_journal(self):
        self.save_receipt()
        before = self.path.read_bytes()
        delivery = read_delivery(self.approval, state_path=self.path)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual((delivery["handoff_id"], delivery["comment_id"], delivery["principal"]),
                         (self.handoff, self.comment["id"], self.principal))
        self.assertEqual(delivery["content"], self.body)

    def test_pending_or_no_delivery_does_not_open_journal(self):
        absent = self.path.with_name("absent")
        self.assertIsNone(read_delivery({"status": "pending"}, state_path=absent))
        self.approval["comments"].pop()
        self.assertIsNone(read_delivery(self.approval, state_path=absent))
        self.assertFalse(absent.exists())

    def test_a_claim_without_native_confirmation_leaves_delivery_unverified(self):
        self.journal.claim(self.principal, self.handoff, self.footprint)
        with self.assertRaises(DeliveryUnverified):
            read_delivery(self.approval, state_path=self.path)

    def test_wrong_native_author_revision_or_content_fails(self):
        self.save_receipt()
        for changes in (dict(author_id=_id(12)), dict(revision=2), dict(deleted_at="2026-12-09"),
                        dict(created_at="2026-12-09T03:39:06Z"),
                        dict(content=self.comment["content"] + "补充正文"),
                        dict(content=self.comment["content"].replace(self.body, "approval-1"))):
            with self.subTest(changes=changes):
                alternate = copy.deepcopy(self.approval)
                alternate["comments"][1].update(changes)
                with self.assertRaises(DeliveryUnverified):
                    read_delivery(alternate, state_path=self.path)

    def test_wrong_marker_incomplete_or_reassigned_lead_fails(self):
        self.save_receipt()
        for changes in (dict(complete=False), dict(lead_id=_id(12)), dict(gateway_principal="github:42")):
            with self.subTest(changes=changes):
                with self.assertRaises(DeliveryUnverified):
                    read_delivery(dict(self.approval, **changes), state_path=self.path)
        self.comment["content"] = self.comment["content"].replace(
            self.comment["content"].split("`")[1].rsplit(":", 1)[1], _id(12))
        with self.assertRaises(DeliveryUnverified):
            read_delivery(self.approval, state_path=self.path)

    def test_duplicate_native_candidates_are_ambiguous(self):
        self.save_receipt()
        self.approval["comments"].append(dict(self.comment, id=_id(12)))
        with self.assertRaises(DeliveryUnverified):
            read_delivery(self.approval, state_path=self.path)

    def test_reads_nested_parent_used_as_original_backend_anchor(self):
        root = dict(id=_id(9), issue_id=_id(3), type="comment", parent_id=None)
        self.approval["comments"][0]["parent_id"] = root["id"]
        self.approval["comments"].insert(0, root)
        self.approval["thread_id"] = root["id"]
        self.save_receipt()
        self.assertEqual(read_delivery(self.approval, state_path=self.path)["thread_id"], _id(4))
