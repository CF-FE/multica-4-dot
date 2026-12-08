"""Offline checks. Set CLOU48_EXPORT and P004_EXPORT to the original export directories."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from uuid import UUID


ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "docs/v2"
OLD = ROOT / "tests/fixtures/adr009_baseline"
MERGED = "replay_multica_clou48.py"
SHADOW = "shadow_multica_clou48.py"
P004 = "replay_fanren_p004_recovery.py"
CLOU48_EXPORT = os.environ.get("CLOU48_EXPORT")
P004_EXPORT = os.environ.get("P004_EXPORT")


def invoke(source, script, mode, *paths, path=None):
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    if path is not None:
        env["PATH"] = str(path)
    options = ["-E"] if source == OLD else []
    return subprocess.run(
        [sys.executable, *options, "-B", str(source / script), mode, *map(str, paths)],
        cwd=source if source == OLD else ROOT,
        env=env, capture_output=True, text=True, timeout=30,
    )


class TestFrozenBaseline(unittest.TestCase):
    def test_sources_and_sqlite_dependency_match_frozen_digests(self):
        for line in (OLD / "SHA256SUMS").read_text().splitlines():
            expected, name = line.split()
            with self.subTest(source=name):
                self.assertEqual(hashlib.sha256((OLD / name).read_bytes()).hexdigest(), expected)


@unittest.skipUnless(LIVE.is_dir(), "requires the local docs/v2 replay scripts")
class TestFetchCompatibility(unittest.TestCase):
    def test_fetch_keeps_multica_queries_and_export_names(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            multica = work / "multica"
            multica.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\"\n")
            multica.chmod(0o700)
            exports = []
            for source in (OLD, LIVE):
                folder = work / source.name
                result = invoke(source, MERGED, "fetch", folder, path=work)
                self.assertEqual(result.returncode, 0, result.stderr)
                exports.append({file.name: file.read_text().splitlines() for file in folder.iterdir()})
        self.assertEqual(exports[0], exports[1])
        issue = "01a1fc36-1ef1-7d6d-aae3-d704032f796d"
        expected = {
            "comments.json": ["comment", "list", issue, "--full"],
            "runs.json": ["runs", issue],
        }
        for run in (
            "01a1fc53-c902-791b-98aa-77c1e0c10ba5", "01a1fc54-6eea-7645-bbee-50266ef9238c",
            "01a1fc57-becf-7e25-84c1-4ff1a2a70ca8", "01a1fc58-83f6-7b5f-9fe7-665553a850d8",
        ):
            expected[f"{run}.json"] = ["run-messages", run]
        prefix = ["--workspace-id", "e25be43b-82b6-419d-9085-bb5c5700b1af", "issue"]
        self.assertEqual(exports[1], {name: [*prefix, *query, "--output", "json"]
                                      for name, query in expected.items()})


@unittest.skipUnless(CLOU48_EXPORT, "set CLOU48_EXPORT to the historical JSON export")
@unittest.skipUnless(LIVE.is_dir(), "requires the local docs/v2 replay scripts")
class TestClou48Migration(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        self.export = Path(CLOU48_EXPORT).resolve()

    def output(self, source, script, mode, *paths):
        result = invoke(source, script, mode, self.export, *paths)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def row(self, path):
        with closing(sqlite3.connect(path)) as db:
            rows = db.execute("SELECT scope, kind, intent, operation_id, payload, result, claimed "
                              "FROM decision_loop_intents").fetchall()
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_old_and_new_seed_and_compare_interoperate_in_separate_processes(self):
        old_db = self.work / "old.sqlite"
        old_seed = self.output(OLD, SHADOW, "seed", old_db)
        old_row = self.row(old_db)
        old_compare = self.output(OLD, SHADOW, "compare", old_db)
        self.assertEqual(self.output(LIVE, MERGED, "compare", old_db), old_compare)
        self.assertEqual(self.output(LIVE, MERGED, "seed", old_db), old_seed)
        self.assertEqual(self.row(old_db), old_row)

        new_db = self.work / "new.sqlite"
        new_seed = self.output(LIVE, MERGED, "seed", new_db)
        new_row = self.row(new_db)
        self.assertEqual(self.output(LIVE, MERGED, "seed", new_db), new_seed)
        self.assertEqual(self.output(OLD, SHADOW, "compare", new_db), old_compare)
        self.assertEqual(self.output(OLD, SHADOW, "seed", new_db), new_seed)
        self.assertEqual(self.row(new_db), new_row)

        for row, seed_output in ((old_row, old_seed), (new_row, new_seed)):
            scope, kind, intent, operation, payload, result, claimed = row
            self.assertEqual(seed_output.split()[-1], operation)
            self.assertEqual(str(UUID(operation)), operation)
            self.assertEqual(json.loads(scope), [
                "e25be43b-82b6-419d-9085-bb5c5700b1af", "475b0f30-b363-428f-85ac-d95fc12fa1ee",
                "01a1fc36-1ef1-7d6d-aae3-d704032f796d", "receipt-handoff",
                "11c62b19-95e8-428d-bfe7-67d9f760bae7",
            ])
            self.assertEqual((kind, intent, result, claimed), ("shadow", "original-obligation", None, 0))
            self.assertEqual(json.loads(payload), {
                "origin": "01a1fc52-0424-7d26-9114-47c2508efc7a",
                "obligation": {
                    "decision": "a4eea797-995b-40a7-ba69-2256b07bb79f",
                    "request": "role-dedicated-research-20261121-v1",
                    "events": ["role-dedicated-research-20261121-v1.application",
                               "role-dedicated-research-20261121-v1.result"],
                },
            })
        self.assertNotEqual(old_row[3], new_row[3])
        self.assertEqual(old_row[:3] + old_row[4:], new_row[:3] + new_row[4:])
        self.assertIn("3/3 次交接", old_compare)
        self.assertIn("原生：取回原委托 | 检查点：待核办 result", old_compare)
        self.assertEqual(old_compare.count("原生：核对原账 | 检查点：核对原账"), 2)
        self.assertIn("原生：交原验收人 | 检查点：交原验收人", old_compare)

    def test_old_replay_and_new_replay_preserve_history_and_receipts(self):
        old = self.output(OLD, MERGED, "replay")
        self.assertEqual(self.output(LIVE, MERGED, "replay"), old)
        self.assertIn("2471", old)
        self.assertEqual(old.count("原生 completed，无业务调用"), 2)
        self.assertIn("实际工具调用 7；按同一读回收口 4", old)
        self.assertIn("重投齐件不补写；异请求只对账", old)
        messages = json.loads((self.export / "01a1fc58-83f6-7b5f-9fe7-665553a850d8.json").read_bytes())
        final = next(message for message in messages if message["seq"] == 22)
        readback = json.JSONDecoder().raw_decode(final["output"])[0]
        self.assertEqual({row["event_id"]: row["receipt_id"] for row in readback["feedback"]}, {
            "role-dedicated-research-20261121-v1.application": "465f6f53-a77f-47c4-92ba-d4000e3e0b08",
            "role-dedicated-research-20261121-v1.result": "15f4cd2f-eb55-4834-bc26-7d7741bebcdf",
        })

    def test_legacy_path_keeps_seed_compare_and_argument_errors(self):
        db = self.work / "legacy.sqlite"
        self.assertEqual(self.output(LIVE, SHADOW, "seed", db), self.output(LIVE, MERGED, "seed", db))
        self.assertEqual(self.output(LIVE, SHADOW, "compare", db), self.output(OLD, SHADOW, "compare", db))
        for script, mode in ((SHADOW, "fetch"), (SHADOW, "seed"), (MERGED, "seed")):
            with self.subTest(script=script, mode=mode):
                result = invoke(LIVE, script, mode, self.export)
                self.assertEqual(result.returncode, 2)

    def test_compare_rejects_missing_empty_foreign_card_and_foreign_role(self):
        seeded = self.work / "seeded.sqlite"
        self.output(OLD, SHADOW, "seed", seeded)
        empty = self.work / "empty.sqlite"
        empty.touch()
        for source, script in ((OLD, SHADOW), (LIVE, MERGED), (LIVE, SHADOW)):
            with self.subTest(source=source, script=script):
                missing = self.work / "missing.sqlite"
                result = invoke(source, script, "compare", self.export, missing)
                self.assertEqual(result.returncode, 1)
                self.assertIn("seed this pilot database before comparing", result.stderr)
                self.assertFalse(missing.exists())
                result = invoke(source, script, "compare", self.export, empty)
                self.assertEqual(result.returncode, 1)
                self.assertIn("no checkpoint for this issue and role", result.stderr)
                for scope_index in (2, 4):
                    foreign = self.work / f"foreign-{scope_index}.sqlite"
                    shutil.copyfile(seeded, foreign)
                    with closing(sqlite3.connect(foreign)) as db, db:
                        scope = json.loads(self.row(seeded)[0])
                        scope[scope_index] = "other"
                        db.execute("UPDATE decision_loop_intents SET scope = ?",
                                   (json.dumps(scope, separators=(",", ":")),))
                    original = self.row(foreign)
                    result = invoke(source, script, "compare", self.export, foreign)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("no checkpoint for this issue and role", result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertEqual(self.row(foreign), original)


@unittest.skipUnless(P004_EXPORT, "set P004_EXPORT to the historical adoption export")
@unittest.skipUnless(LIVE.is_dir(), "requires the local docs/v2 replay scripts")
class TestP004Baseline(unittest.TestCase):
    def test_p004_keeps_its_own_adoption_trajectories(self):
        original = invoke(OLD, P004, "replay", Path(P004_EXPORT).resolve())
        live = invoke(LIVE, P004, "replay", Path(P004_EXPORT).resolve())
        self.assertEqual(original.returncode, 0, original.stderr)
        self.assertEqual(live.returncode, 0, live.stderr)
        self.assertEqual(live.stdout, original.stdout)
        self.assertIn("未入账 follow_registration -> follow_registration -> scan_remaining -> scan_remaining",
                      live.stdout)
        self.assertIn("已入账 scan_remaining -> scan_remaining -> scan_remaining -> scan_remaining", live.stdout)
        self.assertIn("错件对照：仅核对 P004", live.stdout)
