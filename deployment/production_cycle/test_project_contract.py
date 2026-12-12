"""Exercise the shared admission contract with two isolated projects."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

import engine


WORKSPACE = "fixture-workspace"
OWNER = "same-owner"
REGISTRATION = "same-registration"
SCENE = "audio.targeted-rework"
SCENES = {SCENE: "audio", "cover.internal_review": "cover"}


class FixtureAdapter:
    """An execution adapter whose original ledger reserves before submitting."""

    def __init__(self, db, project, *, permit_source=None, lose_response=False, barrier=None):
        self.db = db
        self.source = f"{WORKSPACE}/{project}/{REGISTRATION}"
        self.permit_source = self.source if permit_source is None else permit_source
        self.lose_response = lose_response
        self.barrier = barrier

    def lookup(self):
        with closing(sqlite3.connect(self.db)) as conn:
            row = conn.execute("SELECT status FROM claims WHERE source=?", (self.source,)).fetchone()
        if self.barrier is not None:
            self.barrier.wait(timeout=10)
        return {"status": row[0]} if row else None

    def authorize(self):
        return engine.Permit(self.permit_source, (OWNER, self.permit_source), 1, {"revision": 1})

    def reserve(self, permit):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            reserved = conn.execute("INSERT OR IGNORE INTO claims VALUES (?, 'reconcile')", (permit.source,))
            if reserved.rowcount == 0:
                return engine.Hold({"status": "reconcile"})
        return permit.source

    def submit(self, intent):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("INSERT INTO submissions VALUES (?)", (intent,))
        if self.lose_response:
            raise TimeoutError("fixture lost the committed submission response")
        return {"status": "complete"}

    def receipt(self, intent, response, error):
        if error is not None:
            return {"status": "reconcile"}
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE claims SET status=? WHERE source=?", (response["status"], intent))
        return response


class ProjectContract(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "execution.sqlite3"
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("CREATE TABLE claims (source TEXT PRIMARY KEY, status TEXT NOT NULL)")
            conn.execute("CREATE TABLE submissions (source TEXT NOT NULL)")

    def submission_counts(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return dict(conn.execute("SELECT source, count(*) FROM submissions GROUP BY source"))

    def test_second_project_reuses_scenes_with_the_same_owner(self):
        projects = [dict(workspace_id=WORKSPACE, project_id=name, lead_id=OWNER)
                    for name in ("first-project", "second-project")]
        for policy, foreign in (projects, projects[::-1]):
            for scene, mode in SCENES.items():
                with self.subTest(project=policy["project_id"], scene=scene):
                    snapshot = dict(policy, sample_kind="natural", scene=scene, registration_id=REGISTRATION)
                    self.assertEqual(engine.route_snapshot(snapshot, policy, SCENES), mode)
                    self.assertIsNone(engine.route_snapshot(snapshot, foreign, SCENES))

    def test_unknown_scene_and_foreign_samples_stop(self):
        policy = dict(workspace_id=WORKSPACE, project_id="second-project")
        snapshot = dict(policy, sample_kind="natural", scene=SCENE)
        for changes in (dict(scene="video.production"), dict(scene="fanren-audio/cover_cycle.py"),
                        dict(workspace_id="another-workspace"), dict(sample_kind="exercise")):
            with self.subTest(changes=changes):
                self.assertIsNone(engine.route_snapshot(dict(snapshot, **changes), policy, SCENES))
        self.assertIsNone(engine.route_snapshot(snapshot, policy, {}))
        document = dict(snapshot, scene="document.review", adapter="foreign")
        self.assertEqual(engine.route_snapshot(document, policy, {"document.review": "document"}), "document")

    def test_unique_successor_requires_one_original_ledger_candidate(self):
        self.assertIsNone(engine.unique_successor(()))
        self.assertEqual(engine.unique_successor(("successor",)), "successor")
        with self.assertRaises(engine.Conflict):
            engine.unique_successor(("successor-1", "successor-2"))

    def test_foreign_permit_rejected_and_lost_ack_never_resubmitted(self):
        first = FixtureAdapter(self.db, "first-project", lose_response=True)
        second = FixtureAdapter(self.db, "second-project")
        foreign = FixtureAdapter(self.db, "second-project", permit_source=first.source)
        with self.assertRaises(engine.Conflict):
            engine.dispatch_once(foreign)
        self.assertEqual(self.submission_counts(), {})

        self.assertEqual(engine.dispatch_once(first), {"status": "reconcile"})
        self.assertEqual(engine.dispatch_once(second), {"status": "complete"})
        for project, expected in (("first-project", "reconcile"), ("second-project", "complete")):
            with self.subTest(project=project):
                self.assertEqual(engine.dispatch_once(FixtureAdapter(self.db, project)), {"status": expected})
        self.assertEqual(self.submission_counts(), {first.source: 1, second.source: 1})

    def test_competing_adapters_submit_once(self):
        barrier = Barrier(2)
        adapters = [FixtureAdapter(self.db, "second-project", barrier=barrier) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = [result["status"] for result in pool.map(engine.dispatch_once, adapters)]
        self.assertCountEqual(statuses, ["complete", "reconcile"])
        self.assertEqual(self.submission_counts(), {adapters[0].source: 1})


if __name__ == "__main__":
    unittest.main()
