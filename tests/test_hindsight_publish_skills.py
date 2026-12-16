from argparse import Namespace
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4
import zipfile

from deployment.hindsight.publish_skills import publish


class PublishTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        output = redirect_stdout(StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)
        root = Path(tmp.name)
        self.sid, self.agent, self.ws = (str(uuid4()) for _ in range(3))
        self.args = Namespace(source=root / "source", skill_id=self.sid, workspace_id=self.ws,
                              apply=True, backup_dir=root / "backup", attach_agent=[self.agent])
        self.args.source.mkdir()
        self.body = "---\nname: demo\n---\n测试\n"
        (self.args.source / "SKILL.md").write_text(self.body)
        (self.args.source / "ref.md").write_text("new ref")
        self.skill = dict(workspace_id=self.ws, name="demo", id=self.sid, revision=7,
                          content="old", files=[dict(path="keep", content="original")])
        self.mounts = [{"id": "another", "enabled": False}]
        self.writes = []

    def cli(self, *args, data=None):
        if args[:2] == ("skill", "list"):
            return [self.skill] if self.skill else []
        if args[:2] == ("skill", "get"):
            return deepcopy(self.skill)
        if args[:3] == ("agent", "skills", "list"):
            return deepcopy(self.mounts)
        self.writes.append(args)
        if args[:2] == ("skill", "import"):
            self.assertEqual(args[-2:], ("--on-conflict", "fail"))
            with zipfile.ZipFile(args[3]) as z:
                self.skill = dict(id=self.sid, workspace_id=self.ws, name="demo", revision=1,
                                  content=z.read("SKILL.md").decode(),
                                  files=[dict(path="ref.md", content=z.read("ref.md").decode())])
            return {"skill": self.skill}
        if args[:3] == ("agent", "skills", "add"):
            self.mounts.append({"id": self.sid, "enabled": True})
            return
        self.assertEqual(args[args.index("--base-revision")+1], str(self.skill["revision"]))
        self.skill["revision"] += 1
        if args[:3] == ("skill", "files", "upsert"):
            self.skill["files"].append(dict(path=args[5], content=data))
        else:
            self.assertEqual(args[:2], ("skill", "update"))
            self.skill["content"] = data

    def test_preview_does_not_write(self):
        self.args.apply = False
        publish(self.args, self.cli)
        self.assertFalse(self.writes)
        self.assertFalse(self.args.backup_dir.exists())

    def test_update_preserves_attachment_and_disabled_mount_and_is_idempotent(self):
        self.mounts.append({"id": self.sid, "enabled": False})
        publish(self.args, self.cli)
        self.assertEqual([w[1] for w in self.writes], ["files", "update"])
        backup, = self.args.backup_dir.glob("*.json")
        self.assertEqual(json.loads(backup.read_text())["skill"]["content"], "old")
        self.assertEqual(self.skill["files"][0]["content"], "original")
        self.writes.clear()
        publish(self.args, self.cli)
        self.assertFalse(self.writes)

    def test_import_reads_back_before_attach(self):
        self.skill = None
        self.args.skill_id = None
        (self.args.source / "LICENSE").write_text("MIT")
        publish(self.args, self.cli)
        self.assertEqual(self.skill["content"], self.body)
        self.assertEqual(self.skill["files"][-1], dict(path="LICENSE", content="MIT"))
        self.assertEqual([w[1] for w in self.writes], ["import", "files", "skills"])
        self.assertEqual(self.writes[-1], ("agent", "skills", "add", self.agent, "--skill-ids", self.sid))

    def test_import_drift_does_not_attach_or_overwrite(self):
        self.skill = self.args.skill_id = None

        def drift(*args, data=None):
            result = self.cli(*args, data=data)
            if args[:2] == ("skill", "import"):
                self.skill["content"] = "independent change"
            return result

        with self.assertRaisesRegex(RuntimeError, "import readback"):
            publish(self.args, drift)
        self.assertEqual(len(self.writes), 1)

    def test_drift_stops_before_body_and_attachment(self):
        def drift(*args, data=None):
            result = self.cli(*args, data=data)
            if data is not None:
                self.skill["revision"] += 1
            return result

        with self.assertRaisesRegex(RuntimeError, "readback"):
            publish(self.args, drift)
        self.assertEqual(len(self.writes), 1)

    def test_mismatch_stops_before_write(self):
        self.args.skill_id = str(uuid4())
        with self.assertRaisesRegex(ValueError, "mismatch"):
            publish(self.args, self.cli)
        self.assertFalse(self.writes)

    def test_hidden_file_not_uploaded(self):
        (self.args.source / ".env").write_text("fixture")
        with self.assertRaisesRegex(ValueError, "clean staging"):
            publish(self.args, self.cli)
        self.assertFalse(self.writes)


if __name__ == "__main__":
    unittest.main()
