from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from deployment.hindsight import build_skills, package_cloud, update_windows_skills


class DistributionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.stage = self.root / "stage"
        skill = b"test\n"

        def fixture(repo, commit, path):
            if path.endswith("SOURCE.json"):
                return json.dumps({"adapted_sha256": sha256(skill).hexdigest(),
                                   "adaptation": "fixture"}).encode()
            return skill

        with patch.object(build_skills, "source", fixture), redirect_stdout(StringIO()):
            build_skills.stage(self.stage, None, None)

    def test_host_overlays_keep_provenance_and_do_not_leak_to_cloud(self):
        for host, marker in (("hermes", b"HERMES_SESSION_ID"), ("multica", b"win_kimi_memory.py")):
            directory = self.stage / host / "hindsight-memory"
            meta = json.loads((directory / "SOURCE.json").read_bytes())
            body = (directory / "SKILL.md").read_bytes()
            self.assertIn(marker, body)
            self.assertEqual(meta["adapted_sha256"], sha256(body).hexdigest())
            self.assertEqual(meta["base_sha256"], sha256(b"test\n").hexdigest())
        self.assertEqual((self.stage / "cloud/skills/hindsight-memory/SKILL.md").read_bytes(), b"test\n")

    def test_windows_waits_for_upgrade(self):
        directory = self.root / "hermes"
        directory.mkdir()
        (directory / ".hermes-update-in-progress").touch()
        with patch.dict("os.environ", LOCALAPPDATA=str(self.root)):
            with self.assertRaisesRegex(RuntimeError, "Wait for Hermes"):
                update_windows_skills.update(self.stage, self.root, True)

    def test_cloud_overlay_preserves_app_and_requires_both_references(self):
        suffix = "6b1629a8aaa481919bd0ec9a0ef22b13"
        app = "asdk_app_" + suffix
        name = "dev-" + suffix
        manifest = dict(name=name, version="1.0.0", description="test", author={},
                        interface={}, apps="./.app.json")
        export = dict(plugin=dict(plugin_id="plugin_" + app, scope="USER", discoverability="PRIVATE",
                                  version="1.0.0", current_release_id="old"),
                      contents={".app.json": json.dumps({"apps": {name: {"id": app}}}),
                                ".codex-plugin/plugin.json": json.dumps(manifest)})
        stage = self.stage / "cloud"
        path = self.root / "package.zip"
        with redirect_stdout(StringIO()):
            package_cloud.package(export, stage, "1.0.1", path)
        with zipfile.ZipFile(path) as archive:
            self.assertEqual(len(archive.namelist()), 9)
            self.assertNotIn(".app.json", archive.namelist())
            for file in ("plugin.json", ".codex-plugin/plugin.json"):
                self.assertEqual(json.loads(archive.read(file))["version"], "1.0.1")
        with self.assertRaisesRegex(ValueError, "higher"):
            package_cloud.package(export, stage, "1.0.0", path)
        (stage / "skills/memory-curator/references/hindsight-workflow.md").unlink()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            package_cloud.package(export, stage, "1.0.1", self.root / "invalid.zip")
