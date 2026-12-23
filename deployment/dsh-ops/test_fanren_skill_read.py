"""Local MCP and immutable copy tests, without GitHub, SSH or an active Run."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import fanren_skill_read as reader


class SkillRead(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.cache = self.base / "source"
        self.cache.mkdir()
        self.name = "fanren-script"
        self.files = {"SKILL.md": "编剧".encode(), "scripts/test.py": b"raise Exception"}
        reader.materialize(self.cache / self.name, self.files)
        self.run_dir = self.base / "multica_workspaces/cloud-work-bb5c5700b1af/clou-282-1234567890ab/worktree"
        self.run_dir.mkdir(parents=True)
        digest = hashlib.sha256(b"".join(k.encode() + b"\0" + hashlib.sha256(v).digest()
                                        for k, v in self.files.items())).hexdigest()
        for override in (patch.object(reader, "CACHE", self.cache),
                         patch.dict(reader.PINS, {self.name: digest}),
                         patch.object(Path, "home", return_value=self.base),
                         patch.object(Path, "cwd", return_value=self.run_dir),
                         patch.dict(os.environ, {"MULTICA_AGENT_ID": next(iter(reader.AGENTS)),
                                                 "MULTICA_TASK_ID": "test-1234567890ab"})):
            override.start()
            self.addCleanup(override.stop)

    def call(self, **params):
        return reader.answer({"method": "tools/call",
                              "params": {"name": "read_fanren_skill", "arguments": params}})

    def test_immutable_copy_and_changed_file(self):
        receipt = self.call(skill=self.name)
        directory = self.run_dir / json.loads(receipt["content"][0]["text"])["directory"]
        self.assertEqual(self.call(skill=self.name), receipt)
        self.assertEqual((directory / "scripts/test.py").read_bytes(), self.files["scripts/test.py"])
        (directory / "SKILL.md").write_bytes(b"changed")
        self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual((directory / "SKILL.md").read_bytes(), b"changed")

    def test_no_other_scope_or_corrupt_cache(self):
        for params in ({"skill": "../other"}, {"skill": self.name, "ref": "main"},
                       {"skill": self.name, "command": "push"}):
            self.assertTrue(self.call(**params)["isError"])
        for key in ("MULTICA_AGENT_ID", "MULTICA_TASK_ID"):
            with patch.dict(os.environ, {key: "wrong"}):
                self.assertTrue(self.call(skill=self.name)["isError"])
        (self.cache / self.name / "extra").write_bytes(b"extra")
        self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(list(self.run_dir.iterdir()), [])

    def test_recovered_crlf_copy_is_not_used_or_rewritten(self):
        prior = self.run_dir / (self.name + "-" + reader.REV[:12])
        reader.materialize(prior, {"SKILL.md": b"old\r\n"})
        receipt = self.call(skill=self.name)
        copy = self.run_dir / json.loads(receipt["content"][0]["text"])["directory"]
        self.assertEqual((prior / "SKILL.md").read_bytes(), b"old\r\n")
        self.assertEqual((copy / "SKILL.md").read_bytes(), self.files["SKILL.md"])
        self.assertEqual((copy.parent / ".gitignore").read_bytes(), b"*\n")

    def test_stdio_public_interface(self):
        messages = [{"id":1, "method":"initialize", "params":{"protocolVersion":"2025-03-26"}},
                    {"method":"notifications/initialized"}, {"id":2, "method":"tools/list"}]
        r = subprocess.run([sys.executable, "-IBS", reader.__file__], check=True,
                           input="".join(json.dumps(m)+"\n" for m in messages),
                           text=True, capture_output=True)
        init, listing = map(json.loads, r.stdout.splitlines())
        self.assertEqual(init["result"]["protocolVersion"], "2025-03-26")
        self.assertEqual(listing["result"]["tools"], [reader.TOOL])


if __name__ == "__main__":
    unittest.main()
