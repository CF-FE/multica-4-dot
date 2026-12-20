from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

from first_quota import LIMITS, PRODUCE, REWORK, preview, reserve, validate_limits


class TestFirstQuota(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.row = dict(issue_id=str(uuid4()), workspace_id=str(uuid4()), project_id=str(uuid4()),
                        registration_id=str(uuid4()), grant_id=str(uuid4()), episode="09-01",
                        freeze_sha256="f"*64, text_sha256="a"*64, slot_id="T001_000_019")

    def take(self, action=PRODUCE, limits=LIMITS, seconds=180, **changes):
        row = dict(self.row, registration_id=str(uuid4()))
        return reserve(self.folder, {**row, **changes}, action, seconds, limits)

    def test_read_only_and_retry_limits(self):
        expected = preview(self.folder, self.row, PRODUCE, 180, LIMITS)
        self.assertFalse(list(self.folder.iterdir()))
        with self.assertRaises(ValueError):
            self.take(REWORK)
        self.assertEqual(expected, reserve(self.folder, self.row, PRODUCE, 180, LIMITS))
        self.assertEqual(self.take(REWORK)["rework"], 1)
        self.assertEqual(self.take(REWORK)["rework"], 2)
        with self.assertRaises(ValueError):
            self.take(REWORK)
        with self.assertRaises(ValueError):
            self.take(REWORK, limits=dict(LIMITS, per_slot=0))

    def test_failures_stay_charged_across_grant_run_and_version(self):
        reserve(self.folder, self.row, PRODUCE, 180, LIMITS)
        for changes in (dict(run_id=str(uuid4())), dict(grant_id=str(uuid4())), dict(slot_id="T001_000_002"),
                        dict(freeze_sha256="1"*64), dict(slot_id="T002_000_019", issue_id=str(uuid4())),
                        dict(slot_id="T002_000_019", registration_id=self.row["registration_id"])):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.take(**changes)
        for key in ("text_sha256", "freeze_sha256"):
            with self.assertRaises(ValueError):
                self.take(REWORK, **{key:"b"*64})
        counts = self.take(slot_id="T002_000_019")
        self.assertEqual(counts, dict(first=2, rework=0, claims=2, calls=2, gpu_seconds=360))

    def test_each_cap_and_invalid_configuration(self):
        self.take()
        for key in ("first", "claims", "calls", "gpu_seconds"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.take(slot_id="T002_000_019", limits=dict(LIMITS, **{key:180 if key=="gpu_seconds" else 1}))
        with self.assertRaises(ValueError):
            self.take(REWORK, limits=dict(LIMITS, rework=0))
        for key, value in LIMITS.items():
            for invalid in (True, -1, value+1, 0.1):
                with self.assertRaises(ValueError):
                    validate_limits(dict(LIMITS, **{key:invalid}))
        for seconds in (True, 0, -1, 1.5):
            with self.assertRaises(ValueError):
                self.take(seconds=seconds, slot_id="T003_000_022")

    def test_lost_ledger_does_not_reopen_spent_slots(self):
        prior = self.folder / "role-first-v1" / "claims" / "T004_000_023"
        prior.mkdir(parents=True)
        (prior / "attempt.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "reconcile prior claims"):
            self.take()
        self.assertFalse((self.folder / "first-quota.sqlite3").exists())

    def test_racing_reservations(self):
        def attempt(n):
            try:
                self.take(slot_id=f"T{n:03}_000_012", limits=dict(LIMITS, calls=1))
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(attempt, range(1, 5))), 1)
