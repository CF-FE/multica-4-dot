"""Exercise the hook only against disposable local Git repositories."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HOOK = Path(__file__).resolve().parents[1] / "hooks/pre-push"


class PushReminder(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp).resolve()
        self.env = dict(
            PATH=os.environ["PATH"],
            HOME=temp,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="test",
            GIT_AUTHOR_EMAIL="test@example.com",
            GIT_COMMITTER_NAME="test",
            GIT_COMMITTER_EMAIL="test@example.com",
        )
        self.git("init", "-q", "-b", "main")
        self.git("init", "-q", "--bare", "remote.git")
        self.git("remote", "add", "origin", str(self.root / "remote.git"))
        self.hook = self.root / ".git/hooks/pre-push"
        shutil.copy(HOOK, self.hook)
        self.contract = "docs/v3/contracts/demo.md"
        self.commit(self.contract, "v1")
        self.git("push", "-q", "origin", "main")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], env=self.env, check=True, capture_output=True, text=True, cwd=self.root
        ).stderr

    def commit(self, path, content):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        self.git("add", path)
        self.git("commit", "-q", "-m", "fixture")

    def test_push_range_not_worktree_and_no_block(self):
        self.commit("other", "unrelated")
        (self.root / self.contract).write_text("not committed")
        self.assertNotIn("交付契约", self.git("push", "-q", "origin", "main"))
        self.commit(self.contract, "v2")
        self.commit("other", "next")
        notice = self.git("push", "-q", "origin", "main")
        self.assertIn(self.contract, notice)
        self.assertIn("--manual", notice)
        self.assertNotIn("--apply", notice)
        self.assertNotIn("交付契约", self.git("push", "-q", "origin", "main"))

    def test_new_branch_tag_and_file_deletion(self):
        self.git("checkout", "-q", "-b", "topic")
        self.commit("other", "no contract")
        self.assertNotIn("交付契约", self.git("push", "-q", "origin", "topic"))
        self.git("rm", "-q", self.contract)
        self.git("commit", "-q", "-m", "remove fixture")
        notice = self.git("push", "-q", "origin", "topic")
        self.assertIn("D\t" + self.contract, notice)
        self.assertIn("合入", notice)
        self.git("tag", "test")
        self.assertNotIn("交付契约", self.git("push", "-q", "origin", "refs/tags/test"))
        self.assertNotIn("交付契约", self.git("push", "-q", "origin", "--delete", "topic"))

    def test_unavailable_remote_tip_warns_without_veto(self):
        row = "refs/heads/main " + "a" * 40 + " refs/heads/main " + "b" * 40 + "\n"
        result = subprocess.run(
            [self.hook, "origin", "unused"],
            input=row,
            text=True,
            capture_output=True,
            env=self.env,
            cwd=self.root,
            check=True,
        )
        self.assertIn("--check", result.stderr)

    def test_manuals_and_templates_share_one_reminder(self):
        self.commit("docs/v3/manuals/example.md", "manual")
        self.commit("docs/v3/templates/example.md", "template")
        notice = self.git("push", "-q", "origin", "main")
        self.assertIn("docs/v3/manuals/example.md", notice)
        self.assertIn("docs/v3/templates/example.md", notice)
        self.assertEqual(notice.count("scripts/sync_contracts.py --manual"), 1)
        self.assertNotIn("--apply", notice)
