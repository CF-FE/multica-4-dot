"""Verify the cover registrar overlay against an exact production baseline, then test on temporary data."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


def main():
    here = Path(__file__).resolve().parent
    host = Path.home() / ".config/decision-service/fanren-cover"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=host / "releases/audio-independent-fa0a158/scripts/cover_outcome.py")
    parser.add_argument("--runtime", type=Path, default=host / "runtime-8af20462cd56")
    args = parser.parse_args()
    manifest = json.loads((here / "manifest.json").read_bytes())["cover_outcome.py"]
    before = sha256(args.source.read_bytes()).hexdigest()
    candidates = (manifest["after"], "22b3b6c5b3286fd61dbad7bd5b727066e47b4c746f00ca919fbb9c16d45dcc1a",
                    # CLOU-121 P023 R5 host projection, reviewed 3170c650.
                    "5a22fa698b08cfdf4b778d58061a5fc0c0c8b0428f23889ff316c45af88dae47")
    if before not in (manifest["before"], *candidates):
        parser.error("the source does not match the reviewed baseline or patched version")
    with tempfile.TemporaryDirectory(prefix="fanren-cover-check-") as temp:
        target = Path(temp) / "cover_outcome.py"
        shutil.copyfile(args.source, target)
        if before == manifest["before"]:
            subprocess.run(["patch", "--silent", "--forward", "-p1", "-i", str(here / "cover-successor.patch")],
                           cwd=temp, check=True)
        if sha256(target.read_bytes()).hexdigest() != (manifest["after"] if before == manifest["before"] else before):
            parser.error("patched bytes differ from the reviewed candidate")
        sys.path[:0] = [str(target.parent), str(here), str(args.source.resolve().parent), str(args.runtime.resolve())]
        suite = unittest.defaultTestLoader.loadTestsFromName("test_cover_successor")
        return int(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())


if __name__ == "__main__":
    raise SystemExit(main())
