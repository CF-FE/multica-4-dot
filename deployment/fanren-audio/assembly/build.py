"""Rebuild the pinned 11-07 release from original evidence, never from a live policy."""
import argparse
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
RELEASE = "2a87b7e5fa458a378cb2955c58698ff3db73c0efcaa6476f5fe1aea03fb6432e"


def build(selected, original, policy, out):
    files = {n: (ROOT / n).read_bytes() for n in ("assembly.py", "authority.py", "binding.json")}
    with ZipFile(selected) as z:
        files["manifest.json"] = z.read("manifest.json")
    with ZipFile(original) as z:
        files["rerecord_authority.py"] = z.read("tools/rerecord_authority.py")
    files["project-policy.json"] = policy.read_bytes()
    hashes = "".join(f"{sha256(data).hexdigest()}  {name}\n" for name, data in sorted(files.items())).encode()
    if sha256(hashes).hexdigest() != RELEASE:
        raise ValueError("release manifest mismatch, no package written")
    files["SHA256SUMS"] = hashes
    with ZipFile(out, "x", ZIP_DEFLATED) as z:
        for name, data in sorted(files.items()):
            z.writestr("assembly-v2/" + name, data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for field in ("selected", "original", "policy", "out"):
        parser.add_argument(field, type=Path)
    build(**vars(parser.parse_args()))
