"""Fanren Mac rollout. Stage with new handoffs disabled, then atomically switch the original launcher."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = Path("/Users/ghy/.config/decision-service/fanren-cover")
COVER = ROOT / "cover"
SCRIPT = ROOT / "releases/audio-independent-fa0a158/scripts/cover_outcome.py"
BASE = "5dea28b2e9c657dce7b939a70e6ba75d5684158af9360634a2f40064d3a51da0"
MARK = b'        FANREN_CYCLE_INNER=1 "$root/run" "$@" || exit $?\n'
HOOK = b"""        if [ -x "$root/cover-cycle" ]; then
            "$root/cover-cycle" after "$audio_registration" >&2 || echo "Check original cover receipt: $audio_registration" >&2
        fi
"""
FILES = ("assets.py", "entry.py", "cover_cycle.py", "cycle.py")


def check(ok, msg):
    if not ok:
        raise SystemExit(msg)


def sha(p):
    check(p.is_file() and not p.is_symlink(), str(p))
    return sha256(p.read_bytes()).hexdigest()


def put(path, data, mode=0o600):
    check(not path.is_symlink(), str(path))
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchmod(fd, mode)
            f.write(data)
            f.flush()
            os.fsync(fd)
        os.replace(tmp, path)
        check(path.read_bytes() == data, "readback mismatch")
    finally:
        Path(tmp).unlink(missing_ok=True)


def quiet():
    lines = subprocess.check_output(
        ["/bin/ps", "-axo", "comm=,args="], text=True
    ).splitlines()
    check(
        not any(
            str(ROOT) + "/" in line
            and any(
                x in line
                for x in (
                    "cover_decision.py",
                    "cover_cycle.py",
                    "audio_cycle.py",
                    "audio_speed_bridge.py mac run",
                )
            )
            for line in lines
        ),
        "registrar process active",
    )
    with sqlite3.connect(
        (ROOT / "source.sqlite3").as_uri() + "?mode=ro", uri=True
    ) as db:
        for table in ("outbox", "fanren_outcome_outbox"):
            check(
                not db.execute(
                    "SELECT 1 FROM " + table + " WHERE receipt IS NULL"
                ).fetchone(),
                "pending " + table,
            )


def deploy(action):
    sys.path.insert(0, str(HERE.parent))
    from production_cycle.install import bootstrap, legacy_guard
    if legacy_guard(ROOT, action):
        return
    check(
        ROOT.resolve() == ROOT
        and not COVER.is_symlink()
        and SCRIPT.resolve() == SCRIPT,
        "redirected installation",
    )
    config = json.loads((HERE / "policy.json").read_bytes())
    manifest = json.loads((HERE / "registrar/manifest.json").read_bytes())[
        "cover_outcome.py"
    ]
    active = COVER / "policy.json"
    runner = ROOT / "run"
    original = COVER / "original-run"
    saved = COVER / "original-registrar.py"
    if action == "stage":
        COVER.mkdir(exist_ok=True, mode=0o700)
        if active.exists():
            check(
                json.loads(active.read_bytes()) == config, "only restage dormant code"
            )
        else:
            check(
                not (ROOT / "cover-cycle").exists() and not original.exists(),
                "existing release",
            )
            put(active, (HERE / "policy.json").read_bytes())
        bootstrap(ROOT)
        for name in FILES:
            put(COVER / name, (HERE / name).read_bytes())
        if not (COVER / "slots.sqlite3").exists():
            check(not original.exists(), "never recreate an existing production ledger")
            sys.path.insert(0, str(HERE))
            from cycle import Slots

            Slots(COVER / "slots.sqlite3")
        put(ROOT / "cover-cycle", (HERE / "cover-cycle").read_bytes(), 0o700)
        return
    cfg = json.loads(active.read_bytes())
    check(cfg == dict(config, enabled=cfg["enabled"]), "unreviewed config")
    if action in ("stop-new", "rollback"):
        put(active, (HERE / "policy.json").read_bytes())
        if action == "stop-new":
            return
    check(
        (COVER / "slots.sqlite3").is_file()
        and not (COVER / "slots.sqlite3").is_symlink(),
        "missing ledger",
    )
    for name in FILES:
        check(sha(COVER / name) == sha(HERE / name), "candidate differs: " + name)
    check(sha(ROOT / "cover-cycle") == sha(HERE / "cover-cycle"), "wrapper differs")
    baseline = original if original.exists() else runner
    check(
        sha(baseline) == BASE and baseline.read_bytes().count(MARK) == 1,
        "launcher baseline changed",
    )
    target = baseline.read_bytes().replace(MARK, MARK + HOOK)
    subprocess.run(["/bin/sh", "-n"], input=target, check=True)
    check(runner.read_bytes() in (baseline.read_bytes(), target), "launcher drift")
    check(sha(SCRIPT) in (manifest["before"], manifest["after"]), "registrar drift")
    if action == "enable":
        quiet()
        if not original.exists():
            put(original, runner.read_bytes())
        if not saved.exists():
            check(sha(SCRIPT) == manifest["before"], "missing prior bytes")
            put(saved, SCRIPT.read_bytes())
        check(sha(saved) == manifest["before"], "bad backup")
        with tempfile.TemporaryDirectory(dir=COVER) as temp:
            projected = Path(temp) / SCRIPT.name
            put(projected, saved.read_bytes())
            subprocess.run(
                [
                    "patch",
                    "-s",
                    "-p1",
                    "-i",
                    str(HERE / "registrar/cover-successor.patch"),
                ],
                cwd=temp,
                check=True,
            )
            check(sha(projected) == manifest["after"], "patched registration mismatch")
            quiet()
            if sha(SCRIPT) != manifest["after"]:
                put(SCRIPT, projected.read_bytes(), SCRIPT.stat().st_mode & 0o777)
            if runner.read_bytes() != target:
                put(runner, target, 0o700)
        put(active, (json.dumps(dict(config, enabled=True), indent=2) + "\n").encode())
    if action == "rollback":
        quiet()
        check(
            sha(saved) == manifest["before"] and sha(original) == BASE,
            "invalid backups",
        )
        with sqlite3.connect(
            (COVER / "slots.sqlite3").as_uri() + "?mode=ro", uri=True
        ) as db:
            check(
                not db.execute(
                    "SELECT 1 FROM slots WHERE state!='delivered'"
                ).fetchone(),
                "unresolved handoff",
            )
        put(runner, original.read_bytes(), 0o700)
        put(SCRIPT, saved.read_bytes(), SCRIPT.stat().st_mode & 0o777)
        return
    check(
        runner.read_bytes() == target
        and sha(SCRIPT) == manifest["after"]
        and sha(saved) == manifest["before"],
        "release differs",
    )
    print(
        json.dumps(
            dict(
                launcher=sha(runner),
                registrar=sha(SCRIPT),
                cover=sha(COVER / "cover_cycle.py"),
                enabled=json.loads(active.read_bytes())["enabled"],
            )
        )
    )


if __name__ == "__main__":
    check(
        len(sys.argv) == 2
        and sys.argv[1] in ("stage", "enable", "verify", "stop-new", "rollback"),
        "invalid action",
    )
    os.umask(0o077)
    deploy(sys.argv[1])
