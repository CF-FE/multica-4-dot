"""CLOU-166. Install immutable adapters, switch all three launchers with one file."""
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

ROOT = Path("/Users/ghy/.config/decision-service/fanren-cover")
HERE = Path(__file__).resolve().parent
PYTHON = "/Users/ghy/work/github-ghy/decision-service/.venv/bin/python"
PREVIOUS = b"3260be43a377e08aa6646720bd073f5812cb84f96835f8d823687d15decf3c0a\n"
PACE_FILES = ("audio_pace.py", "audio_pace_policy.py", "dialogue_pace.py")
# Release identity includes path order. Keep the legacy bootstrap subset separate.
SHARED = (
    "engine.py", "transport.py", "fanren.py", "history.py", "evidence.py",
    "handoff_trace.py", "outcome.py", "pause_repair.py",
)
FILES = (
    "production_cycle/engine.py",
    "production_cycle/entry.py",
    "production_cycle/transport.py",
    "fanren-audio/audio_cycle.py",
    "fanren-cover/cover_cycle.py",
    "fanren-cover/cycle.py",
    "fanren-cover/assets.py",
    "fanren-audio/pace_gate.py",
    "production_cycle/fanren.py",
    "production_cycle/history.py",
    "production_cycle/evidence.py",
    "production_cycle/handoff_trace.py",
    "production_cycle/outcome.py",
    "production_cycle/pause_repair.py",
    "fanren-audio/pause_preview.py",
    "fanren-audio/repair_review.py",
    "fanren-audio/dispatch_guard.py",
    "production_cycle/selection.py",
    "fanren-audio/role_adapter.py",
    "fanren-audio/role_package.py",
    "fanren-audio/role_reader.py",
    "fanren-audio/role_scopes.json",
    "fanren-audio/role_first.py",
    "fanren-audio/role_record.py",
    "fanren-audio/role_window.py",
    "fanren-audio/win_role.py",
    "fanren-audio/role_cast.py",
    "production_cycle/audio_integrity.py",
    "fanren-audio/role_adopt.py",
    "fanren-audio/win_assembly.py",
    "fanren-audio/selection_plan.py",
)
PACE = Path("/Users/ghy/work/github-ghy/fanren-work/scripts")
ORIGINAL = {
    "audio-cycle": "fda219eb5c3f3081301259de02d5595fadd1d27732c5465349db0262cdd944ea",
    "cover-cycle": "928a22e765983e375ba62c8620c5ad12f0b81be05c039e4d8741ce4a8d3f7346",
    "run": "33d01a3fe7a4d667660b3d0a8726a37c07cc5d391e3962db3363f97895fd6dce",
}
DEPS = {
    "cycle/audio_cycle.py": "ba386b8e88002220fc3f9210efb0143906330dc0bd40be2d905e7548530ae504",
    "cycle/warm.py": "067f387f9879ff7ce7678a97e4368026f4bb125a3483ee70542bdf22c38cc850",
    "cycle/settings.json": "d509bf0a9284f66a5b4577036ef83d4fcbdc73b4b03f0f67d1918d3d59c6a3ca",
    "cover/cover_cycle.py": "6850b5bf84eabad3be45fa649603783200af2a142de59b5773cb86bf1a7540af",
    "cover/entry.py": "a47d18cff4b2078884fce685f16686a630a5435ef5ccf193405da92ec08226b5",
    "cover/cycle.py": "57da25cafbdfc74217920e19c682b2c940111876375a307a94cd3a6675ed0ee3",
    "cover/assets.py": "d674268cab49a6269d339759961132d92025cb8bea41997cbfaa263973069c4d",
    "releases/audio-independent-fa0a158/scripts/cover_outcome.py":
        "22b3b6c5b3286fd61dbad7bd5b727066e47b4c746f00ca919fbb9c16d45dcc1a",
    "releases/audio-independent-fa0a158/scripts/outcome_report_provenance.py":
        "7847b564594f12b688dea2906775f3bf63da2c61aabf1b36ed90b557778177bf",
}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    check(path.resolve() == path and path.is_file(), f"not a physical file: {path}")
    return path.read_bytes()


def put(path, body, mode=0o600):
    check(path.resolve() == path, "unexpected link")
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            os.fchmod(fd, mode)
            out.write(body)
            out.flush()
            os.fsync(fd)
        os.replace(temp, path)
        check(read(path) == body, "readback failed")
    finally:
        Path(temp).unlink(missing_ok=True)


def release_id(items):
    digest = sha256()
    for name, content in items:
        digest.update(name.encode())
        digest.update(sha256(content).digest())
    return digest.hexdigest()


def launcher(name, original):
    # Bind the release once per call. Legacy is also the interrupted-install fallback.
    select = b'IFS= read -r selected < "$root/production/active"'
    entry = b'"$root/production/$selected/production_cycle/entry.py"'
    if name == "run":
        marker = b'        FANREN_CYCLE_INNER=1 "$root/run" "$@" || exit $?\n'
        block = (b'        if ! '+select+b'; then echo "Check original continuation receipt" >&2; exit 0; fi\n'
                 b'        if [ "$selected" != legacy ]; then\n'
                 b'            "$python" -I -B '+entry+b' after "$audio_registration" >&2 || '
                 b'echo "Check original continuation: $audio_registration" >&2\n'
                 b'            exit 0\n        fi\n')
    else:
        marker = b'root='+str(ROOT).encode()+b'\n'
        block = (select+b' || exit 1\nif [ "$selected" != legacy ]; then\n'
                 b'    exec '+PYTHON.encode()+b' -I -B '+entry+b' '+name.split("-")[0].encode()
                 +b' "$@"\nfi\n')
    check(original.count(marker) == 1, "launcher anchor changed")
    result = original.replace(marker, marker+block)
    subprocess.run(["/bin/sh", "-n"], input=result, check=True)
    return result


def audit(root, entry):
    policy = json.loads(read(root/"pilot.json"))
    cover = json.loads(read(root/"cover/policy.json"))
    check((policy["project_id"], policy["workspace_id"], policy["lead_id"]) ==
          (cover["project"], cover["workspace"], cover["lead"]), "identity drift")
    counts = {}
    with sqlite3.connect((root/"source.sqlite3").as_uri()+"?mode=ro", uri=True) as db:
        for registration, scene in db.execute(
                "SELECT id,json_extract(snapshot,'$.scene') FROM fanren_outcome_units"):
            mode = entry.route(db, registration, policy)
            if mode:
                check(entry.SCENES[scene] == mode, "route mismatch")
                from production_cycle.fanren import successor_id
                successor_id(db, registration)
            counts[mode or "skipped"] = counts.get(mode or "skipped", 0)+1
        for name in ("outbox", "fanren_outcome_outbox"):
            counts[name] = db.execute(f"SELECT count(*) FROM {name} WHERE receipt IS NULL").fetchone()[0]
    with sqlite3.connect((root/"cover/slots.sqlite3").as_uri()+"?mode=ro", uri=True) as db:
        counts["slots"] = dict(db.execute("SELECT state,count(*) FROM slots GROUP BY state"))
    return counts


def legacy_guard(root, action):
    """Old operator commands must not replace just one adapter after migration."""
    if not (root/"production/active").exists():
        return False
    if action == "stop-new":
        return False
    check(action == "verify", "shared deployment: use production_cycle/install.py")
    mode = "audit" if read(root/"production/active") == b"legacy\n" else "verify"
    result = deploy(root, mode)
    if mode == "audit":
        for name, digest in ORIGINAL.items():
            check(sha256(read(root/name)).hexdigest() == digest, "wrappers staged, use shared audit")
    print(json.dumps(result, sort_keys=True))
    return True


def bootstrap(root):
    """Include common imports for a standalone pre-migration lab install."""
    shared = root/"production_cycle"
    check(shared.resolve()==shared, "linked common source")
    shared.mkdir(mode=0o700, exist_ok=True)
    for name in SHARED:
        src, dest = read(HERE/name), shared/name
        if not dest.exists():
            put(dest,src)
        check(read(dest)==src,"common bootstrap differs")


def deploy(root, action):
    base = root/"production"
    check(base.resolve() == base and root.resolve() == root, "linked release root")
    stage = action == "stage"
    if stage:
        base.mkdir(mode=0o700, exist_ok=True)
    check(base.is_dir() and base.stat().st_uid == os.getuid() and not base.stat().st_mode & 0o077,
          "missing or unsafe release directory")
    with (base/".lock").open("a" if stage else "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for name, digest in DEPS.items():
            check(sha256(read(root/name)).hexdigest() == digest, "dependency changed: "+name)
        if root == ROOT and action in ("enable", "verify"):
            check(sha256(read(root/"audio-speed-bridge/audio_speed_slots.py")).hexdigest()
                  == "1950f10306433f8843daefc6e6dd080f390fc9570c743a2e7641caa60992ecc9",
                  "verify the installed Mac managed dispatch callback before activation")
        files = {n: read(HERE.parent/n) for n in FILES}
        for n in PACE_FILES:
            files["fanren-audio/pace/"+n] = read(PACE/n)
        revision = release_id(files.items())
        release = base/revision
        active = base/"active"
        if stage and not active.exists():
            for name, digest in ORIGINAL.items():
                check(sha256(read(root/name)).hexdigest() == digest, "unknown launcher")
            put(active, b"legacy\n")
        current = read(active)
        target = (revision+"\n").encode()
        check(current in (b"legacy\n", PREVIOUS, target), "different release active")
        if action == "rollback" and (base/PREVIOUS.decode().strip()).exists():
            action = "restore-previous"
        if current == PREVIOUS or action == "restore-previous":
            previous = base/PREVIOUS.decode().strip()
            # This adjacent release has the same ordered manifest, including pace files.
            digest = release_id((name, read(previous/name)) for name in files)
            check(digest == previous.name, "previous release changed")
        for n,v in files.items():
            p = release/n
            if stage and not p.exists() and current != target:
                check(p.resolve() == p, "linked release")
                p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                put(p,v)
            check(read(p) == v, "release drift: "+n)
            if n.endswith(".json"):
                json.loads(v)
            else:
                compile(v, n, "exec")
        wrappers = {}
        for name,digest in ORIGINAL.items():
            backup = base/("original-"+name)
            now = read(root/name)
            if stage and not backup.exists() and sha256(now).hexdigest() == digest:
                put(backup, now)
            old = read(backup)
            check(sha256(old).hexdigest() == digest, "invalid launcher backup")
            new = launcher(name, old)
            check(now in (old,new), "concurrent launcher change")
            if current in (target, PREVIOUS) or action in ("verify","enable","restore-previous"):
                check(now == new, "incomplete wrapper installation")
            wrappers[name] = old,new,now
        # Audit in a fresh interpreter so a cached checkout module cannot mask a broken release.
        counts = json.loads(subprocess.check_output(
            [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "_audit", str(root), revision],
            timeout=30))
        if action == "verify":
            check(current == target, "engine not active")
        if action == "restore-previous":
            check(current in (target, PREVIOUS) and read(active) == current, "unexpected active release")
            check(not counts["outbox"] and not counts["fanren_outcome_outbox"], "pending source receipt")
            put(active, PREVIOUS)
        if action in ("enable", "rollback") and current != (target if action=="enable" else b"legacy\n"):
            check(not counts["outbox"] and not counts["fanren_outcome_outbox"], "pending source receipt")
            check(read(active) == current, "concurrent switch")
            put(active, target if action=="enable" else b"legacy\n")
        if action in ("stage", "rollback"):
            for name,(old,new,now) in wrappers.items():
                wanted = old if action=="rollback" else new
                check(read(root/name) == now, "concurrent replacement")
                if wanted != now:
                    put(root/name, wanted, 0o700)
        return dict(candidate=revision, active=read(active).decode().strip(), **counts)


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 4 and sys.argv[1] == "_audit":
        import importlib.util
        root, identifier = Path(sys.argv[2]), sys.argv[3]
        check(len(identifier) == 64 and all(c in "0123456789abcdef" for c in identifier), "invalid revision")
        module = root/"production"/identifier/"production_cycle/entry.py"
        spec = importlib.util.spec_from_file_location("engine_entry", module)
        entry = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(entry)
        print(json.dumps(audit(root, entry)))
        sys.exit(0)
    check(sys.argv[1:] in (["stage"], ["enable"], ["verify"], ["rollback"], ["audit"], ["restore-previous"]), "bad action")
    print(json.dumps(deploy(ROOT, sys.argv[1]), sort_keys=True))
