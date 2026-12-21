"""Stage only the readback program. Keep the administrative bundle private."""
from hashlib import sha256
import json
from pathlib import Path
import stat
import subprocess
import sys


PROGRAM = ("voice_readback.py", "run_scope.py", "first_release.py", "first-179.json",
           "first_episode.py", "role_source.py", "voice_catalog.py", "managed_voice.py")


def physical(path):
    if (not path.is_absolute() or path.resolve(strict=True) != path or path.is_symlink()
            or getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError("redirected program path")
    return path


def inventory(folder):
    files = {}
    for path in physical(folder).iterdir():
        if not physical(path).is_file() or path.stat().st_nlink != 1:
            raise ValueError("irregular program file")
        files[path.name] = sha256(path.read_bytes()).hexdigest()
    return files


def pin(files):
    return sha256(json.dumps(files, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def acl(path):
    raw = subprocess.check_output(["icacls.exe", str(physical(path))], timeout=15)
    # Compare the inherited ACEs including principals. Do not change any ACL.
    rows = [r.strip() for r in raw.splitlines() if b"(" in r]
    if not rows:
        raise ValueError("no readable permissions")
    rows[0] = rows[0].split(b" ", 1)[1].strip()
    return sorted(rows)


def stage(root, expected, reference):
    if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
        raise ValueError("invalid management pin")
    physical(root.parent)
    physical(root)
    if reference.parent.parent != root or not physical(reference).is_file():
        raise ValueError("expected reviewed program under the integration root")
    src = root / ("first-standby-"+expected[:16])
    files = inventory(src)
    if pin(files) != expected:
        raise ValueError("management bundle changed")
    subset = {name:files[name] for name in PROGRAM}
    dest = root / ("first-readback-"+pin(subset)[:16])
    inherited = acl(reference.parent)
    if acl(root) != inherited or not any(r.endswith(b"\\CodexSandboxUsers:(I)(OI)(CI)(RX)") for r in inherited):
        raise ValueError("not the reviewed program read policy")
    created = not dest.exists()
    if created:
        dest.mkdir()  # Windows 0700 suppresses the reviewed reader inheritance.
    if acl(physical(dest)) != inherited:
        raise ValueError("directory permissions differ")
    if created:
        for name in PROGRAM:
            data = physical(src/name).read_bytes()
            if sha256(data).hexdigest() != subset[name]:
                raise ValueError("source changed")
            with (dest/name).open("xb") as f:
                f.write(data)
    if inventory(dest) != subset or any(acl(dest/name) != acl(reference) for name in PROGRAM):
        raise ValueError("reader differs from reviewed program or permissions")
    return pin(subset)


if __name__ == "__main__":
    if sys.platform != "win32" or not (sys.flags.isolated and sys.flags.dont_write_bytecode and sys.flags.no_site):
        raise SystemExit("Windows -IBS required")
    root = Path.home()/".multica/integrations"
    print(stage(root, sys.argv[1], root/"first-check-9b966f0d89754441"/"first_identity.py"))
