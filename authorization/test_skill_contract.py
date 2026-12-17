"""Offline checks. This test only invokes --help and never uses a task identity."""
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SkillContract(unittest.TestCase):
    def test_cli_examples(self):
        help_text = subprocess.check_output(
            [sys.executable, "-IB", str(ROOT / "deployment/fanren-audio/qualification/qualify.py"), "--help"],
            text=True,
        )
        flags = set(re.findall(r"--[a-z-]+", help_text)) - {"--help"}
        targets = [ROOT / "skills/authorization-guard/SKILL.md"]
        landing = (ROOT / "authorization/README.md").read_text()
        self.assertIn("docs/operations.md", landing)
        self.assertNotIn("p023-guard/guard.py", landing)
        audio = ROOT.parent / "fanren-work/skills/qwen-tts-skill/references/v2-audio-continuation.md"
        if audio.exists():
            targets.append(audio)
        for path in targets:
            with self.subTest(path=path):
                body = path.read_text()
                self.assertNotRegex(body, r"--prepare|--prepublish-check|\brevalidated\b")
                self.assertFalse(flags - set(re.findall(r"--[a-z-]+", body)))
                self.assertIn("registered", body)

    def test_cloud_guidance(self):
        for name in ("skills/authorization-guard/SKILL.md",
                     "plugin/multica-backend/skills/multica-dot/references/reconciliation.md"):
            body = (ROOT / name).read_text()
            for tool in ("list_authorizations", "get_authorization", "check_authorization",
                         "get_authorization_receipt", "list_authorization_events",
                         "list_authorization_policies"):
                self.assertRegex(body, rf"\b{tool}\b")


if __name__ == "__main__":
    unittest.main()
