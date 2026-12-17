import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID
from cycle import Slots, check_permission, next_version


def uid(n):
    return str(UUID(int=n))


class Contract(unittest.TestCase):
    def setUp(self):
        guard = patch("cycle.guarded_claim", side_effect=lambda subject, effect: effect())
        self.guard = guard.start()
        self.addCleanup(guard.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / "ledger"
        self.slots = Slots(self.db)

    def test_three_versions_one_grant_and_lost_ack(self):
        previous = None
        for i in range(1, 4):
            source = uid(i)
            row = self.slots.reserve(
                source, "q", 3, str(i), previous, {"version": next_version(source), "plan":{"method":"layout"}}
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
            return Slots(self.db).reserve(source, "q", 3, "abc", None, {"v": "1", "plan":{"method":"layout"}})[
                "state"
            ]

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(run, range(8))).count("new"), 1)
        with self.assertRaises(ValueError):
            self.slots.reserve(uid(2), "q", 3, "different", source, {})
        with self.assertRaises(ValueError):
            self.slots.reserve(source, "other", 3, "abc", None, {})
        self.slots.sending(source, {"v": "1", "plan":{"method":"layout"}})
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

    def test_uncontrolled_generation_cannot_claim_or_spend(self):
        source, dispatch = uid(53), uid(54)
        data = {"plan":{"method":"imagegen"}}
        self.slots.reserve(source, "grant", 1, "abc", None, data)
        self.slots.sending(source, data)
        self.slots.posted(source, dispatch)
        with self.assertRaisesRegex(ValueError, "writer not enforced"):
            self.slots.claim(source, dispatch, uid(55))
        self.guard.assert_not_called()
        with self.slots.write() as db, self.assertRaisesRegex(sqlite3.IntegrityError, "image writer"):
            db.create_function("fanren_cover_permit", 3, lambda *_: 1)
            db.execute("UPDATE slots SET claimant='legacy' WHERE source=?", (source,))
        self.assertEqual(self.slots.get(source)["state"], "posted")

    def test_upgrade_existing_ledger_once(self):
        from install_claim_guard import install

        with self.slots.write() as db:
            db.execute("DROP TRIGGER fanren_cover_guard_v1")
        source = uid(56)
        self.slots.reserve(source, "grant", 1, "abc", None, {})
        self.slots.sending(source, {})
        self.slots.posted(source, uid(57))
        with self.assertRaisesRegex(ValueError, "interlock"):
            Slots(self.db).claim(source, uid(57), uid(58))
        self.guard.assert_not_called()
        path = self.db.resolve()
        backup, rows = install(path)
        self.assertTrue(Path(backup).is_file())
        self.assertEqual(install(path), ("present", rows))
        with self.slots.write() as db, self.assertRaises(sqlite3.OperationalError):
            db.execute("UPDATE slots SET claimant='legacy'")

    def test_guard_interlock_rejection_and_lost_ack(self):
        source, dispatch, claimant = uid(40), uid(41), uid(42)
        self.slots.reserve(source, "grant", 1, "abc", None, {"version": next_version(source), "plan":{"method":"layout"}})
        self.slots.sending(source, {"version": next_version(source), "plan":{"method":"layout"}})
        self.slots.posted(source, dispatch)
        with self.slots.write() as db, self.assertRaises(sqlite3.OperationalError):
            db.execute("UPDATE slots SET claimant=?,state='claimed' WHERE source=?", (claimant, source))
        self.guard.side_effect = PermissionError("blocked")
        with self.assertRaises(PermissionError):
            self.slots.claim(source, dispatch, claimant)
        self.assertEqual(self.slots.get(source)["state"], "posted")

        def timeout(subject, effect):
            self.assertEqual(subject["operation_id"], source)
            self.assertEqual(subject["version"], "abc")
            effect()
            raise TimeoutError("receipt lost")

        self.guard.side_effect = timeout
        with self.assertRaises(TimeoutError):
            self.slots.claim(source, dispatch, claimant)
        self.assertFalse(Slots(self.db).claim(source, dispatch, uid(43)))
        self.assertEqual(self.guard.call_count, 2)
        self.assertEqual(self.slots.get(source)["claimant"], claimant)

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
