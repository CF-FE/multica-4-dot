import copy
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase


class CutoverMigration(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.repo = Path(__file__).resolve().parents[1]
        self.managed = dict(workspace_id="workspace", instance_id="test-instance", mode="managed",
                            cutover_ref="stop-receipt", old_writer_stopped=True,
                            standard=dict(after_cursor=14, after_utc="2026-12-09T09:45:02Z"),
                            approvers=["old-approver"], actions={"test": {"endpoint": "accepted"}})
        self.drained = dict(mode="drain", pilot_jobs={"t5-historical": "a" * 64})
        self.projects = dict(schema_version=2, projects={"project": self.managed, "old": self.drained})
        self.pilots = [dict(project_id="old", job_id="t5-historical", payload_hash="a" * 64,
                            action="t5-receipt-check", endpoint="accepted")]

    def convert(self):
        projects, pilots = self.root / "projects.json", self.root / "pilots.json"
        projects.write_text(json.dumps(self.projects))
        pilots.write_text(json.dumps(self.pilots))
        script = self.repo / "deployment/t5-handoff/migrate_v2.py"
        result = subprocess.run(
            [sys.executable, "-B", script, projects, pilots], cwd=self.repo, text=True,
            env=dict(os.environ, PYTHONPATH=str(self.repo)), capture_output=True, timeout=10,
        )
        self.assertEqual(set(self.root.iterdir()), {projects, pilots})
        self.assertEqual(json.loads(projects.read_text()), self.projects)
        self.assertEqual(json.loads(pilots.read_text()), self.pilots)
        return result

    def test_carries_prior_boundary_and_hash_without_static_permissions(self):
        result = self.convert()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {
            "schema_version": 3,
            "projects": {"project": {"generation": 1, "workspace_id": "workspace", "instance_id": "test-instance",
                                     "mode": "managed", "cutover_ref": "stop-receipt",
                                     "standard": {"after_cursor": 14, "after_utc": "2026-12-09T09:45:02Z"}}},
            "history": {}, "pilots": {"old": {"t5-historical": "a" * 64}}, "workspaces": {}, "delegations": {},
        })

    def test_rejects_changed_pilot_and_missing_stop_receipt(self):
        original = copy.deepcopy(self.pilots[0])
        for change, reason in (({"payload_hash": "b" * 64}, "missing_pilot"),
                               ({"endpoint": "delivered"}, "invalid_pilot")):
            with self.subTest(reason=reason):
                self.pilots[0] = dict(original, **change)
                failed = self.convert()
                self.assertEqual(failed.returncode, 2)
                self.assertIn(reason, failed.stderr)
                self.assertEqual(failed.stdout, "")
        self.pilots[0] = original
        self.managed["old_writer_stopped"] = False
        failed = self.convert()
        self.assertEqual(failed.returncode, 2)
        self.assertIn("no_cutover", failed.stderr)
        self.assertEqual(failed.stdout, "")
