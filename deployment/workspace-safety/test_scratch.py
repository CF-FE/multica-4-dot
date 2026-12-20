import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from unittest import TestCase, mock
from uuid import uuid4

import scratch


class ScratchTests(TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(self.base.rmdir)
        self.root = self.base / "scratch"
        self.root.mkdir(mode=0o700)
        self.addCleanup(self.root.rmdir)
        self.run_id = str(uuid4())
        self.enterContext(mock.patch.dict(os.environ, MULTICA_TASK_ID=self.run_id))
        self.enterContext(mock.patch.object(scratch, "user_root", return_value=self.root))

    def test_empty_exact_once(self):
        data = scratch.scratch(self.run_id)
        child = Path(data["path"])
        self.assertEqual(child.parent, self.root)
        self.assertTrue(scratch.scratch(self.run_id, data["receipt"])["released"])
        with self.assertRaises((OSError, ValueError)):
            scratch.scratch(self.run_id, data["receipt"])
        self.assertFalse(child.exists())

    def test_missing_run_and_invalid_paths(self):
        for run in ("", ".", "..", "/", str(self.root), str(uuid4()), "0"*32):
            with self.assertRaises(ValueError):
                scratch.scratch(run)
        del os.environ["MULTICA_TASK_ID"]
        with self.assertRaises(ValueError):
            scratch.scratch(self.run_id)
        for args in ([], ["release", self.run_id], ["create", self.run_id, str(self.root)]):
            p = subprocess.run([sys.executable, "-IB", str(Path(scratch.__file__).resolve()), *args],
                               cwd=self.base, capture_output=True)
            self.assertEqual(p.returncode, 2)

    def test_reject_other_run_and_nonempty(self):
        data = scratch.scratch(self.run_id)
        child = Path(data["path"])
        self.addCleanup(child.rmdir)
        for token in ("", ".", "..", str(self.root), "0"*32+":"+"0"*64):
            with self.assertRaises((ValueError, OSError)):
                scratch.scratch(self.run_id, token)
        other = str(uuid4())
        with mock.patch.dict(os.environ, MULTICA_TASK_ID=other):
            with self.assertRaises(ValueError):
                scratch.scratch(self.run_id, data["receipt"])
            with self.assertRaises((ValueError, OSError)):
                scratch.scratch(other, data["receipt"])
        keep = child / "evidence"
        keep.write_bytes(b"keep")
        self.addCleanup(keep.unlink)
        with self.assertRaisesRegex(ValueError, "nonempty"):
            scratch.scratch(self.run_id, data["receipt"])
        self.assertEqual(keep.read_bytes(), b"keep")

    def test_replaced(self):
        data = scratch.scratch(self.run_id)
        child = Path(data["path"])
        old = child.rename(self.root / "saved")
        self.addCleanup(old.rmdir)
        child.mkdir()
        self.addCleanup(child.rmdir)
        with self.assertRaisesRegex(ValueError, "identity changed"):
            scratch.scratch(self.run_id, data["receipt"])

    def test_parent_replaced(self):
        data = scratch.scratch(self.run_id)
        child = Path(data["path"])
        old = self.root.rename(self.base / "saved")
        self.addCleanup(old.rmdir)
        self.root.mkdir(mode=0o700)
        (old / child.name).rename(child)
        self.addCleanup(child.rmdir)
        with self.assertRaisesRegex(ValueError, "identity changed"):
            scratch.scratch(self.run_id, data["receipt"])

    def test_redirected_root(self):
        target = self.base / "other"
        target.mkdir()
        self.addCleanup(target.rmdir)
        link = self.base / "link"
        if os.name == "nt":
            subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(link),str(target)], check=True)
            self.addCleanup(link.rmdir)
        else:
            link.symlink_to(target, target_is_directory=True)
            self.addCleanup(link.unlink)
        with mock.patch.object(scratch,"user_root",return_value=link):
            with self.assertRaises((OSError, ValueError)):
                scratch.scratch(self.run_id)
        self.assertFalse(list(target.iterdir()))

    def test_ignore_environment(self):
        real = REAL_ROOT()
        with mock.patch.dict(os.environ, TEMP=".", TMP=".", HOME=".", LOCALAPPDATA=".", USERPROFILE="."):
            self.assertTrue(real.is_absolute())
            self.assertEqual(REAL_ROOT(), real)


REAL_ROOT = scratch.user_root
