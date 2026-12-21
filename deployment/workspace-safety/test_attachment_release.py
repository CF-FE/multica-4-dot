from hashlib import sha256
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import os

import attachment_release as release
import attachment_scope as scope


class Release(TestCase):
    def test_swapped_or_linked_target_is_not_evidence(self):
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            original=root/"one"
            original.write_bytes(b"[]")
            other=root/"two"
            other.write_bytes(b"[]")
            with original.open("rb") as f:
                with self.assertRaises(scope.Stop):
                    scope.check_file(other,f)
                os.link(original,root/"linked")
                with self.assertRaises(scope.Stop):
                    scope.check_file(original,f)
                if os.name!="nt":
                    alias=root/"alias"
                    alias.symlink_to(other)
                    with self.assertRaises(scope.Stop):
                        scope.plain(alias)

    def test_stage_reuse_and_drift(self):
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            data=release.build()
            pin=sha256(data).hexdigest()
            self.assertEqual(pin,"815f0e82bd90d32d570a5d62465184e69edbb32f82094763c3fd9582ac841900")
            with self.assertRaises(ValueError):
                release.stage(data,b"bad",root)
            dst=release.stage(data,pin,root)
            self.assertEqual(dst,release.stage(data,pin,root))
            (dst/"binding.json").write_text("changed")
            with self.assertRaises(ValueError):
                release.stage(data,pin,root)

    def test_native_download_and_wrong_digest(self):
        with TemporaryDirectory() as directory:
            root=Path(directory).resolve()
            exe=root/".multica/bin/multica.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            folder=root/".review-0"
            folder.mkdir()
            ctx=dict(temp=folder,cwd=root,workspace_id="ws")
            target=folder/"test.json"
            handle=io.BytesIO(b"[]")
            def cli(args,**kw):
                self.assertEqual(args[3:],["attachment","download","id","-o",folder.name])
                self.assertEqual(kw["cwd"],root)
                for name in ("TEMP","TMP","TMPDIR"):
                    self.assertEqual(kw["env"][name],str(folder))
                return SimpleNamespace(returncode=0,stdout=scope.json.dumps(dict(
                    id="id",filename=target.name,path=str(target))))
            with patch.object(Path,"home",return_value=root), patch.object(scope,"check_file"), \
                    patch.dict(scope.os.environ,MULTICA_CLI_PATH=str(exe),MULTICA_TOKEN="fixture"), \
                    patch.object(scope.subprocess,"run",side_effect=cli):
                self.assertEqual(scope.download(ctx,"id",target.name,2,scope.sha(b"[]"),handle),b"[]")
                with self.assertRaises(scope.Stop):
                    scope.download(ctx,"id",target.name,2,"3"*64,handle)
                with patch.object(scope.subprocess,"run",return_value=SimpleNamespace(
                        returncode=0,stdout=scope.json.dumps(dict(
                            id="id",filename=target.name,path=str(root/target.name))))):
                    with self.assertRaisesRegex(scope.Stop,"foreign_download"):
                        scope.download(ctx,"id",target.name,2,scope.sha(b"[]"),handle)
