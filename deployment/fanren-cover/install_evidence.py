"""Stage and switch the cover evidence reader while preserving its original ledger."""

import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from production_cycle.install import ROOT, PYTHON, check, put, read

V1 = "cover-evidence-v1"
V2 = "cover-evidence-v2"
ENTRY = "cover_evidence.py"
SUPPLEMENT = "supplement_evidence.py"
COMMON = "production_cycle/evidence.py"
BASELINE = {
    f"{V1}/{ENTRY}": {"01dcee5abad831c4a186eedb11bfe5ba3f2c38232cf6a04e69ece879ca4f6cca"},
    f"{V1}/{SUPPLEMENT}": {"6c9ee9130d7e0f4c6bfb32700440ef4c903d392054685af748592cd50bd70776"},
}
DEPENDENCIES = {
    "runtime-8af20462cd56/decision_service/project_rules.py": {
        "73babd241129459cd083d8e5778f641b27154a6c25e883acd1a5778eef6e8f01",
    },
    "cover/cover_cycle.py": {"6850b5bf84eabad3be45fa649603783200af2a142de59b5773cb86bf1a7540af"},
    "cover/cycle.py": {"57da25cafbdfc74217920e19c682b2c940111876375a307a94cd3a6675ed0ee3"},
    "cover/assets.py": {"d674268cab49a6269d339759961132d92025cb8bea41997cbfaa263973069c4d"},
    "cycle/warm.py": {"067f387f9879ff7ce7678a97e4368026f4bb125a3483ee70542bdf22c38cc850"},
    "cycle/settings.json": {"d509bf0a9284f66a5b4577036ef83d4fcbdc73b4b03f0f67d1918d3d59c6a3ca"},
    "releases/audio-independent-fa0a158/scripts/cover_outcome.py": {
        "ad27ccfd6a1bf91e8686c72c47694a673791c2628218049af6a51671e781e36b",
        "22b3b6c5b3286fd61dbad7bd5b727066e47b4c746f00ca919fbb9c16d45dcc1a",
    },
}


def digest(data):
    return sha256(data).hexdigest()


def read_pinned(root, files):
    digests = {}
    for name, allowed in files.items():
        actual = digest(read(root / name))
        check(actual in allowed, "unrecognized evidence dependency: " + name)
        digests[name] = actual
    return digests


def launcher(root, release):
    entry = shlex.quote(str(root / release / ENTRY))
    return f'#!/bin/sh\nset -eu\numask 077\nexec {shlex.quote(PYTHON)} -I -B {entry} "$@"\n'.encode()


def previous_launcher(root):
    # Original v1 used explicit double quotes around both paths.
    return f'#!/bin/sh\nset -eu\numask 077\nexec "{PYTHON}" -I -B "{root / V1 / ENTRY}" "$@"\n'.encode()


def state(root):
    command = root / "cover-evidence"
    body = read(command)
    mode = stat.S_IMODE(command.stat().st_mode)
    check(mode in (0o600, 0o700), "unexpected evidence launcher mode")
    if body == previous_launcher(root):
        return body, mode, V1
    check(body == launcher(root, V2), "unrecognized evidence launcher")
    return body, mode, V2


def sources():
    return {
        ENTRY: read(HERE / ENTRY),
        SUPPLEMENT: read(HERE / SUPPLEMENT),
        COMMON: read(HERE.parent / COMMON),
    }


def bundle(root, stage=False):
    release = root / V2
    check(release.resolve() == release, "linked evidence release")
    files = sources()
    for name, body in files.items():
        path = release / name
        compile(body, str(path), "exec")
        check(path.resolve() == path, "linked evidence candidate")
        if stage and not path.exists():
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            put(path, body)
        check(read(path) == body, "evidence release drift: " + name)
    return {name: digest(body) for name, body in files.items()}


def probe(root):
    """Verify the isolated entry loads only the pinned release and preserves the old lock."""
    release = root / V2
    entry = release / ENTRY
    program = """from pathlib import Path
import sys
root, release, evidence = map(Path, sys.argv[1:])
sys.path[:0] = [str(release), str(evidence)]
import cover_evidence, supplement_evidence
from production_cycle import evidence as common
assert Path(cover_evidence.__file__).resolve() == release / 'cover_evidence.py'
assert Path(supplement_evidence.__file__).resolve() == release / 'supplement_evidence.py'
assert Path(common.__file__).resolve() == release / 'production_cycle/evidence.py'
assert cover_evidence.LOCKS == root / 'cover-evidence-v1'
"""
    subprocess.run([PYTHON, "-I", "-B", "-c", program, str(root), str(release), str(root / "cover")],
                   check=True, timeout=15)
    subprocess.run([PYTHON, "-I", "-B", str(entry), "--help"], capture_output=True, check=True, timeout=15)


def deploy(root, action):
    check(root.resolve() == root and root.is_dir(), "linked or unavailable evidence root")
    command = root / "cover-evidence"
    if action == "verify":
        _, mode, active = state(root)
        base = read_pinned(root, {**BASELINE, **DEPENDENCIES})
        files = bundle(root) if active == V2 else {}
        return dict(active=active, enabled=bool(mode & stat.S_IXUSR), files=files, baselines=base)

    lock_path = root / ".cover-evidence-release.lock"
    with os.fdopen(os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        body, mode, active = state(root)
        if action in ("rollback", "restore-previous"):
            read_pinned(root, BASELINE)
            target, target_mode, release = previous_launcher(root), mode, V1
        elif action == "stop":
            target, target_mode, release = body, 0o600, active
        else:
            base = read_pinned(root, {**BASELINE, **DEPENDENCIES})
            files = bundle(root, stage=action in ("stage", "install"))
            probe(root)
            if action in ("stage", "install"):
                return dict(active=active, staged=V2, files=files, baselines=base)
            check(action == "activate", "invalid evidence release operation")
            check(read_pinned(root, {**BASELINE, **DEPENDENCIES}) == base, "evidence baseline changed")
            target, target_mode, release = launcher(root, V2), 0o700, V2
        check(state(root) == (body, mode, active), "evidence launcher changed during release")
        if (target, target_mode) != (body, mode):
            put(command, target, target_mode)
        check(state(root) == (target, target_mode, release), "evidence launcher readback differs")
        return dict(active=release, enabled=bool(target_mode & stat.S_IXUSR))


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("stage", "install", "activate", "verify", "stop", "rollback",
                                            "restore-previous"))
    print(json.dumps(deploy(ROOT, parser.parse_args().action), sort_keys=True))
