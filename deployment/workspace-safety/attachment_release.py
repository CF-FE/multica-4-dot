"""Build the pinned, non-executable transport bundle. Verify a staged copy by independent digest."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import stat

ROOT = Path(__file__).resolve().parent
SCRIPTS = ("run_scope.py", "attachment_scope.py", "attachment_smoke.py", "attachment_pair.py",
           "public_evidence.py", "test_public_evidence.py",
           "attachment_checks.py", "audio_evidence.py", "test_attachment_checks.py",
           "test_audio_evidence.py", "test_run_scope.py", "test_attachment_scope.py")
CONFIG = ("binding.json", "test-pair.json")


def build():
    files = {name: (ROOT / name).read_bytes() for name in SCRIPTS}
    for name in CONFIG:
        files[name] = json.dumps(json.loads((ROOT / ("attachment-"+name)).read_bytes()),
                                 sort_keys=True).encode()
    return json.dumps({k: base64.b64encode(v).decode() for k, v in files.items()}, sort_keys=True).encode()


def stage(data, expected, root):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("wrong release digest")
    blobs = json.loads(data)
    if set(blobs) != set(SCRIPTS + CONFIG):
        raise ValueError("unexpected files")
    files = {k: base64.b64decode(v,validate=True) for k,v in blobs.items()}
    folder = root / ("attachment-" + expected[:16])
    for d in (root.parent,root):
        if (not d.is_absolute() or d.resolve(strict=True)!=d
                or getattr(d.lstat(),"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("unsafe installation root")
    if not folder.exists():
        folder.mkdir()  # Inherit the reviewed integration directory's program read access.
        for name, raw in files.items():
            with (folder/name).open("xb") as f:
                f.write(raw)
    if folder.resolve(strict=True) != folder or set(x.name for x in folder.iterdir()) != set(files):
        raise ValueError("unexpected release folder")
    for name, raw in files.items():
        f=folder/name
        if (f.is_symlink() or f.stat().st_nlink != 1 or not f.is_file() or
                getattr(f.lstat(),"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                f.read_bytes() != raw):
            raise ValueError("release file mismatch")
    return folder


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle",type=Path)
    parser.add_argument("--stage",metavar="EXPECTED_SHA256")
    args=parser.parse_args()
    if args.stage is None:
        raw=build()
        with args.bundle.open("xb") as f:
            f.write(raw)
        print(hashlib.sha256(raw).hexdigest())
    else:
        print(stage(args.bundle.read_bytes(),args.stage,Path.home()/".multica/integrations"))
