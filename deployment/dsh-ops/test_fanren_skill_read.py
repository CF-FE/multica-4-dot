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

    def test_only_audio_writer_receives_new_audio(self):
        name = "fanren-audio"
        latest = self.cache.parent / reader.AUDIO_REV / name
        reader.materialize(self.cache / name, self.files)
        pin = reader.PINS[self.name]
        with patch.dict(reader.PINS, {name: pin}), patch.object(reader, "AUDIO_PIN", pin):
            for agent in reader.AGENTS - {reader.AUDIO_AGENT}:
                with patch.dict(os.environ, {"MULTICA_AGENT_ID":agent}):
                    self.assertEqual(json.loads(self.call(skill=name)["content"][0]["text"])["commit"], reader.REV)
            with patch.dict(os.environ, {"MULTICA_AGENT_ID":reader.AUDIO_AGENT}):
                self.assertTrue(self.call(skill=name)["isError"])
                latest.parent.mkdir()
                reader.materialize(latest, self.files)
                r = json.loads(self.call(skill=name)["content"][0]["text"])
                self.assertEqual(r["commit"], reader.AUDIO_REV)
                self.assertTrue(r["directory"].endswith(reader.AUDIO_REV[:12]))
                self.assertEqual(json.loads(self.call(skill=self.name)["content"][0]["text"])["commit"], reader.REV)
                (latest / "SKILL.md").write_bytes(b"changed")
                self.assertTrue(self.call(skill=name)["isError"])

    def test_squad_workdir_and_out_of_scope_siblings(self):
        directory = self.run_dir.with_name("workdir")
        directory.mkdir()
        with patch.object(Path, "cwd", return_value=directory):
            result = self.call(skill=self.name)
            relative = json.loads(result["content"][0]["text"])["directory"]
            path = directory / relative
            self.assertEqual((path / "SKILL.md").read_bytes(), self.files["SKILL.md"])
            with patch.dict(os.environ, {"MULTICA_TASK_ID": "wrong-000000000000"}):
                self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(relative, "fanren-skills/" + self.name + "-" + reader.REV[:12])
        worker = self.call(skill=self.name)
        self.assertEqual(relative, json.loads(worker["content"][0]["text"])["directory"])
        for bad in (directory.parent, directory / "nested", directory.with_name("workdir2"),
                    self.base / "AppData/Local/MulticaReview/runs" / directory.relative_to(
                        self.base / "multica_workspaces")):
            with patch.object(Path, "cwd", return_value=bad):
                self.assertTrue(self.call(skill=self.name)["isError"])

    def test_leader_resume_requires_same_issue_agent_and_workspace(self):
        directory = self.run_dir.with_name("workdir")
        (directory / ".multica").mkdir(parents=True)
        agent = "ebe008e0-c3bf-455a-856c-453dcd34d0bd"
        ws = "e25be43b-82b6-419d-9085-bb5c5700b1af"
        owner = dict(workspace_id=ws, task_id="12345678-0000-0000-0000-1234567890ab")
        meta = dict(managed_by="multica-daemon-managed-env", workspace_id=ws, agent_id=agent, issue_id="case")
        context = dict(managed_by="multica-daemon-task", agent_id=agent, issue_id="case")
        files = [(directory.parent / ".task_owner", owner),
                 (directory.parent / ".managed_env.json", meta),
                 (directory / ".multica/daemon_task_context.json", context)]
        for path, item in files:
            path.write_text(json.dumps(item))
        with patch.object(Path, "cwd", return_value=directory), patch.dict(os.environ, {
            "MULTICA_TASK_ID":"12345678-0000-0000-0000-ffffffffffff",
            "MULTICA_AGENT_ID":agent, "MULTICA_WORKSPACE_ID":ws}):
            self.assertEqual(reader.run_directory(), directory)
            for path, item in files:
                for key in item:
                    path.write_text(json.dumps({**item, key: "other"}))
                    self.assertTrue(self.call(skill=self.name)["isError"])
                    path.write_text(json.dumps(item))
            with patch.dict(os.environ, {"MULTICA_WORKSPACE_ID": "other"}):
                self.assertTrue(self.call(skill=self.name)["isError"])

    def test_immutable_copy_and_changed_file(self):
        receipt = self.call(skill=self.name)
        directory = self.run_dir / json.loads(receipt["content"][0]["text"])["directory"]
        self.assertEqual(self.call(skill=self.name), receipt)
        self.assertEqual((directory / "scripts/test.py").read_bytes(), self.files["scripts/test.py"])
        (directory / "SKILL.md").write_bytes(b"changed")
        self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual((directory / "SKILL.md").read_bytes(), b"changed")

    def test_existing_directory_is_not_taken_over(self):
        dest = self.run_dir / "fanren-skills"
        dest.mkdir()
        (dest / "user.txt").write_bytes(b"untouched")
        self.assertTrue(self.call(skill=self.name)["isError"])
        self.assertEqual(list(dest.iterdir()), [dest / "user.txt"])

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
