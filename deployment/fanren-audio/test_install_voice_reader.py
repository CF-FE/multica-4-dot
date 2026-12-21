from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import install_voice_reader as installer


class ReaderStage(unittest.TestCase):
    def test_only_program_files_inherit_reviewed_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            ref = root / "verified" / "check.py"
            ref.parent.mkdir()
            ref.write_bytes(b"reference")
            src = root / "staging"
            src.mkdir()
            for name in (*installer.PROGRAM, "private.txt"):
                (src/name).write_bytes(name.encode())
            digest = installer.pin(installer.inventory(src))
            src = src.rename(root / ("first-standby-" + digest[:16]))
            with patch.object(installer, "acl", return_value=[b"host\\CodexSandboxUsers:(I)(OI)(CI)(F)"]):
                with self.assertRaises(ValueError):
                    installer.stage(root, digest, ref)
                self.assertFalse(list(root.glob("first-readback-*")))
            with patch.object(installer, "acl", return_value=[b"host\\CodexSandboxUsers:(I)(OI)(CI)(RX)"]):
                pin = installer.stage(root, digest, ref)
                dst = root / ("first-readback-" + pin[:16])
                self.assertEqual(set(installer.inventory(dst)), set(installer.PROGRAM))
                self.assertEqual(installer.stage(root, digest, ref), pin)
                (dst/"voice_catalog.py").write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    installer.stage(root, digest, ref)
                self.assertEqual((dst/"voice_catalog.py").read_bytes(), b"changed")
                (src/"first-179.json").write_bytes(b"drift")
                with self.assertRaisesRegex(ValueError, "management bundle"):
                    installer.stage(root, digest, ref)
