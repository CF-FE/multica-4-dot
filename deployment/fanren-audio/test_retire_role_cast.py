"""Filesystem-only restore and drift checks."""
from pathlib import Path
import json
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from retire_role_cast import digest, release, verify_zip


class RetireRoleCast(unittest.TestCase):
    def test_previous_partial_retirement(self):
        with TemporaryDirectory() as root:
            root = Path(root).resolve()
            hashes = {"win_role.py":digest(b"entry"),"role_cast.py":digest(b"body")}
            folder = root / digest(json.dumps(hashes, sort_keys=True).encode())
            folder.mkdir()
            (folder/"role_cast.py").write_bytes(b"body")
            with ZipFile(root/"prior.zip", "w") as z:
                z.writestr("retired-292e51d/"+folder.name+"/win_role.py.retired", b"entry")
            with ZipFile(root/"prior.zip") as z:
                self.assertEqual(release(folder, z), {"role_cast.py":hashes["role_cast.py"]})
                (folder/"role_cast.py").write_bytes(b"changed")
                with self.assertRaises(RuntimeError):
                    release(folder, z)

    def test_archive_content_and_members(self):
        with TemporaryDirectory() as root:
            path = Path(root)/"fixture.zip"
            with ZipFile(path, "w") as z:
                z.writestr("cast.retired", b"old")
            verify_zip(path, {"cast.retired": digest(b"old")})
            for expected in ({}, {"cast.retired": digest(b"new")}, {"other":digest(b"old")}):
                with self.assertRaises(RuntimeError):
                    verify_zip(path, expected)
