import json
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from check_win_identity import check, verify_identity


class IdentityTest(unittest.TestCase):
    def test_read_only(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            bridge = root / "audio-speed-bridge"
            bridge.mkdir()
            expected = {}
            for name in ("guard_writer.py", "endpoint.json", "audio_speed_slots.py"):
                (bridge / name).write_text(name)
                expected[name] = sha256(name.encode()).hexdigest()
            actor = dict.fromkeys(("workspace", "project", "issue", "agent", "task"), "fixture")
            resolve = Mock(return_value=(actor, "secret", [{"private": "secret"}]))
            result = check(root, expected, resolve)
            self.assertFalse(result["execution_permitted"])
            self.assertNotIn("secret", json.dumps(result))
            resolve.assert_called_once_with(bridge / "guard_writer.py", "recording.claim")
            self.assertNotIn("slot_sha256", verify_identity(bridge, expected, Mock(return_value=resolve.return_value)))
            with self.assertRaises(PermissionError):
                verify_identity(bridge, expected, lambda *_: ({}, "secret", []))
            for directory in ("releases", "old-staging", "stage-before-guard-id", "old-rollback"):
                old = bridge / directory / "old"
                old.mkdir(parents=True)
                script = old / "install.PS1"
                script.write_text("obsolete")
                with self.assertRaisesRegex(PermissionError, "retired entry"):
                    check(root, expected, resolve)
                script.rename(old / "install.PS1.retired")
            (bridge / "endpoint.json").write_text("drift")
            with self.assertRaises(PermissionError):
                check(root, expected, resolve)
            self.assertEqual(resolve.call_count, 1)
