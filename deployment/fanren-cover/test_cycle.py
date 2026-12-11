import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID
from cycle import Slots, check_permission, require, next_version


def uid(n):
    return str(UUID(int=n))


class Contract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "ledger"
        self.slots = Slots(self.db)

    def test_three_versions_one_grant_and_lost_ack(self):
        previous = None
        for i in range(1, 4):
            source = uid(i)
            row = self.slots.reserve(
                source, "q", 3, str(i), previous, {"version": next_version(source)}
            )
            self.assertEqual(row["state"], "new")
            self.assertEqual(
                Slots(self.db).reserve(source, "q", 3, str(i), previous, row["data"])[
                    "state"
                ],
                "intent",
            )
            self.assertTrue(self.slots.sending(source, row["data"]))
            self.assertFalse(self.slots.sending(source, row["data"]))
            self.slots.posted(source, uid(20 + i))
            self.assertTrue(self.slots.claim(source, uid(20 + i), uid(10 + i)))
            self.assertFalse(Slots(self.db).claim(source, uid(20 + i), uid(10 + i)))
            files = {"original": {"sha256": str(i + 1)}, "masked": {"id": uid(i)}}
            self.slots.finish(source, uid(10 + i), uid(30 + i), files)
            with self.assertRaises(ValueError):
                self.slots.finish(
                    source,
                    uid(10 + i),
                    uid(30 + i),
                    dict(files, masked={"id": uid(88)}),
                )
            previous = source
        with self.assertRaisesRegex(ValueError, "exhausted"):
            self.slots.reserve(uid(4), "q", 3, "4", previous, {})

    def test_concurrent_replay_and_mixed_sources(self):
        source = uid(1)

        def run(_):
            return Slots(self.db).reserve(source, "q", 3, "abc", None, {"v": "1"})[
                "state"
            ]

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(run, range(8))).count("new"), 1)
        with self.assertRaises(ValueError):
            self.slots.reserve(uid(2), "q", 3, "different", source, {})
        with self.assertRaises(ValueError):
            self.slots.reserve(source, "other", 3, "abc", None, {})
        self.slots.sending(source, {"v": "1"})
        self.slots.posted(source, uid(20))
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(
                sum(
                    pool.map(
                        lambda i: Slots(self.db).claim(source, uid(20), uid(30 + i)),
                        range(8),
                    )
                ),
                1,
            )

    def test_permission_requires_original_author_or_exact_attestation(self):
        proposal = dict(id=uid(22), created_at="2026-12-01T08:30:00Z")
        expected = dict(
            request_id="cover-x", project_id=uid(2), issue_ref="original", scope="one"
        )
        policy = {"approver": uid(3), "attestor": "g8-private-approval"}
        receipt = dict(
            expected,
            status="approved",
            decision="approved",
            attested_by=policy["attestor"],
            approver_id=uid(3),
            reply_ref="private",
            attested_at="2026-12-01T08:40:00Z",
        )
        self.assertTrue(check_permission(policy, proposal, expected, [], receipt))
        for change in (
            {"status": "pending"},
            {"scope": "two"},
            {"decision": "declined"},
            {"attested_by": "x"},
            {"issue_ref": "another"},
            {"approver_id": uid(4)},
            {"project_id": uid(8)},
        ):
            with self.assertRaises(ValueError):
                check_permission(
                    policy, proposal, expected, [], dict(receipt, **change)
                )
        row = dict(
            id=uid(23),
            created_at="2026-12-01T08:45:00Z",
            revision=1,
            parent_id=uid(22),
            author_id=uid(3),
            author_type="member",
            content="同意",
        )
        self.assertTrue(check_permission(policy, proposal, expected, [row], None))
        for mod in (
            {"revision": 2},
            {"parent_id": None},
            {"author_type": "agent"},
            {"deleted_at": "now"},
        ):
            with self.assertRaises(ValueError):
                check_permission(policy, proposal, expected, [dict(row, **mod)], None)
        with self.assertRaises(ValueError):
            check_permission(
                policy, proposal, expected, [row, dict(row, content="撤回")], receipt
            )
