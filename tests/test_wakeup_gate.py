from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import UUID

from unblock.wakeup_gate import gate


WORKSPACE, PROJECT, OTHER_PROJECT, ISSUE, OTHER_ISSUE = (
    str(UUID(int=i)) for i in range(1, 6)
)
CLOUD = "a" * 64
TENCENT = "b" * 64
SECOND = "c" * 64


class WakeupGateTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "unblock.sqlite3"
        db = sqlite3.connect(self.db)
        db.execute("CREATE TABLE unblock_notifications (old_data TEXT)")
        db.execute("INSERT INTO unblock_notifications VALUES ('preserve')")
        db.commit()
        db.close()

    def step(self, action, token=CLOUD, owner="cloud", *, project=PROJECT, issue=ISSUE):
        return gate(self.db, action, WORKSPACE, project, issue, token, owner)

    def test_before_migration_status_is_read_only_and_legacy_table_is_preserved(self):
        self.assertEqual(self.step("status"), "absent")
        self.assertEqual(self.step("complete"), "absent")
        self.assertEqual(self.step("abort"), "absent")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),
                             [("unblock_notifications",)])
        self.assertEqual(self.step("claim"), "won")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT old_data FROM unblock_notifications").fetchone(),
                             ("preserve",))

    def test_same_fact_after_completion_and_cross_owner_cooldown(self):
        with patch("unblock.wakeup_gate.time_ns", return_value=1_000_000_000_000) as clock:
            self.assertEqual(self.step("claim"), "won")
            self.assertEqual(self.step("claim"), "pending")
            self.assertEqual(self.step("status"), "pending")
            self.assertEqual(self.step("complete"), "done")
            self.assertEqual(self.step("status"), "done")
            self.assertEqual(self.step("abort"), "done")
            clock.return_value += 179_999_000_000
            self.assertEqual(self.step("claim", TENCENT, "tencent"), "busy")
            self.assertEqual(self.step("complete"), "done")
            clock.return_value += 1_000_000
            self.assertEqual(self.step("claim", TENCENT, "tencent"), "won")
            self.assertEqual(self.step("claim"), "done")

    def test_other_scope_or_owner_cannot_release_or_complete(self):
        self.assertEqual(self.step("claim"), "won")
        for owner, project in (("tencent", PROJECT), ("cloud", OTHER_PROJECT), ("tencent", OTHER_PROJECT)):
            for action in ("complete", "abort", "status"):
                self.assertEqual(self.step(action, owner=owner, project=project), "absent")
            self.assertEqual(self.step("claim", owner=owner, project=project), "busy")
        self.assertEqual(self.step("claim", TENCENT, "tencent", project=OTHER_PROJECT), "busy")
        self.assertEqual(self.step("claim", TENCENT, "tencent", issue=OTHER_ISSUE), "won")
        self.assertEqual(self.step("status"), "pending")
        self.assertEqual(self.step("abort"), "released")
        self.assertEqual(self.step("abort"), "absent")
        self.assertEqual(self.step("claim", SECOND, "tencent", project=OTHER_PROJECT), "won")

    def test_cloud_can_continue_after_confirmed_cloud_write_only(self):
        with patch("unblock.wakeup_gate.time_ns", return_value=1_000_000_000_000):
            self.assertEqual(self.step("claim"), "won")
            self.assertEqual(self.step("claim", SECOND), "busy")
            self.assertEqual(self.step("complete"), "done")
            self.assertEqual(self.step("claim", SECOND), "won")
            self.assertEqual(self.step("complete", SECOND), "done")
            self.assertEqual(self.step("claim", TENCENT, "tencent"), "busy")
            self.assertEqual(self.step("claim", TENCENT, "tencent", issue=OTHER_ISSUE), "won")
            self.assertEqual(self.step("complete", TENCENT, "tencent", issue=OTHER_ISSUE), "done")
            self.assertEqual(self.step("claim", SECOND, "tencent", issue=OTHER_ISSUE), "busy")
            self.assertEqual(self.step("claim", CLOUD, "cloud", issue=OTHER_ISSUE), "busy")

    def test_exact_abort_leaves_a_new_attempt_possible_with_same_token(self):
        self.assertEqual(self.step("claim"), "won")
        self.assertEqual(self.step("abort"), "released")
        self.assertEqual(self.step("status"), "absent")
        self.assertEqual(self.step("claim"), "won")
        self.assertEqual(self.step("complete"), "done")

    def test_competing_writers_across_projects_win_once(self):
        workers = (
            (CLOUD, "cloud", PROJECT),
            (CLOUD, "cloud", PROJECT),
            (TENCENT, "tencent", PROJECT),
            (SECOND, "tencent", OTHER_PROJECT),
        )
        ready = Barrier(len(workers))

        def claim(worker):
            token, owner, project = worker
            ready.wait(timeout=10)
            state = self.step("claim", token, owner, project=project)
            return worker, state

        with ThreadPoolExecutor(max_workers=len(workers)) as pool:
            replies = list(pool.map(claim, workers))
        [winner] = [worker for worker, state in replies if state == "won"]
        for worker, state in replies:
            self.assertTrue(state in {"won", "pending"} if worker == winner else state == "busy")
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM unblock_wakeup_reservations").fetchone(), (1,))

    def test_process_loss_never_expires_pending(self):
        # Simulate the writer being killed after the database commit and before
        # sharing any information about the state of the remote POST.
        program = (
            "import sys, time\n"
            "from unblock.wakeup_gate import gate\n"
            "print(gate(*sys.argv[1:]), flush=True)\n"
            "time.sleep(20)\n"
        )
        with subprocess.Popen(
            [sys.executable, "-B", "-c", program, str(self.db), "claim",
             WORKSPACE, PROJECT, ISSUE, CLOUD, "cloud"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as process:
            try:
                self.assertEqual(process.stdout.readline().strip(), "won")
                self.assertIsNone(process.poll())
            finally:
                process.kill()
                process.communicate(timeout=5)
        with patch("unblock.wakeup_gate.time_ns", return_value=9_000_000_000_000_000_000):
            self.assertEqual(self.step("claim", TENCENT, "tencent", project=OTHER_PROJECT), "busy")
            self.assertEqual(self.step("claim"), "pending")
            self.assertEqual(self.step("complete"), "done")
            self.assertEqual(self.step("status"), "done")

    def test_invalid_inputs_and_missing_database_fail_closed(self):
        fields = ["claim", WORKSPACE, PROJECT, ISSUE, CLOUD, "cloud"]
        for index, invalid in (
            (0, "release"), (0, []), (1, WORKSPACE.replace("-", "")),
            (2, "not-a-project"), (3, "AAAAAAAA-AAAA-4AAA-AAAA-AAAAAAAAAAAA"), (4, CLOUD.upper()),
            (4, CLOUD + "\n"), (5, "operator"), (5, ["cloud"]),
        ):
            args = fields.copy()
            args[index] = invalid
            with self.subTest(index=index, invalid=invalid), self.assertRaises(ValueError):
                gate(self.db, *args)
        with self.assertRaises(ValueError):
            gate(":memory:", *fields)
        missing = self.db.with_name("missing.db")
        with self.assertRaises(FileNotFoundError):
            gate(missing, *fields)
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
