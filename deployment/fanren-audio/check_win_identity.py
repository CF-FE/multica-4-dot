"""Read-only check in the original Windows Multica Run. Never forward the caller's token."""
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import sys

ROOT = Path("D:/fanren-workspace")
ACTION = "recording.claim"


DIGESTS = {'guard_writer.py': '8460aca19139509660f5549b36c2fd3c7615a960d148f9e78278f79a931fec47', 'endpoint.json': '69b7c23bc9c0ccf350f607d7c0a4c0c2395a9767e8b36520cc179e9445bb63af', 'cert.pem': '669f739b07447abba8471ad52398009f6dae362d3f4075aa598ab839048ed2a2'}


DIGESTS.update({
    "managed_voice.py": "c0b62b80ba9793a8671f2958394e057fc302fbbfdbd24713c7cfa694e0c2dd95",
    "audio_speed_slots.py": "9a5c2197e49c640e176fe2913532c6207a034188fe4b9f3828d0246c16bac078",
    "audio_speed_bridge.py": "b1b8b46677f0c3c3d508d387e1a8a746205779873adbc8e1ab0eb7365a74ffdb",
    "audio_speed_supervisor.py": "e840ca293418ae9f12bd8452669e64234cf8980a795e2de1bc25e76655cdaa23",
    "speed_evidence.json": "a1d76fdba6e645620cd52b0e36aa42cb7d9f528cabe823ffa46edf30ea6ca175"
})


def check(root, guard, resolve):
    if (root / "audio-speed-runtime/audio_speed_slots.py").exists():
        raise PermissionError("old writer present")
    folder = root / "audio-speed-bridge"
    # A stale bridge release can carry its own unguarded slots provider.
    for retired in folder.iterdir():
        if retired.is_dir() and (retired.name in ("backups", "releases") or
                retired.name.endswith(("-staging", "-rollback")) or
                retired.name.startswith(("before-guard-", "stage-before-guard-"))):
            if any(f.suffix.lower() in (".py", ".ps1") for f in retired.rglob("*")):
                raise PermissionError("retired entry present")
    result = verify_identity(folder, guard, resolve)
    result["slot_sha256"] = sha256((folder / "audio_speed_slots.py").read_bytes()).hexdigest()
    return result


def verify_identity(folder, guard, resolve):
    for name, expected in guard.items():
        live = folder / name
        if not live.is_file() or live.resolve() != live or sha256(live.read_bytes()).hexdigest() != expected:
            raise PermissionError("unverified writer")
    actor, _, bindings = resolve(folder / "guard_writer.py", ACTION)
    if not all(actor.get(k) for k in ("workspace", "project", "issue", "agent", "task")):
        raise PermissionError("missing task context")
    return {"identity": "verified", "action": ACTION, "bindings": len(bindings),
            "task": actor["task"], "issue": actor["issue"], "agent": actor["agent"], "project": actor["project"],
            "execution_permitted": False}


class MissingNativeRun(PermissionError):
    pass


def native(file, action):
    if not os.getenv("MULTICA_AGENT_ID") or not (os.getenv("MULTICA_TASK_ENV_FILE") or
            (os.getenv("MULTICA_TASK_ID") and os.getenv("MULTICA_TOKEN"))):
        raise MissingNativeRun()
    return runpy.run_path(str(file))["resolve"](action)


def main():
    if sys.platform != "win32":
        raise SystemExit("run on win-work only")
    try:
        if sys.argv[1:] == ["--identity-only"]:
            public = {k: DIGESTS[k] for k in ("guard_writer.py", "cert.pem", "endpoint.json")}
            result = verify_identity(Path(__file__).resolve().parent, public, native)
            result["bridge_verified"] = False
        elif not sys.argv[1:]:
            result = check(ROOT, DIGESTS, native)
        else:
            raise SystemExit("expected no arguments or --identity-only")
    except MissingNativeRun:
        result = {"identity": "UNKNOWN", "failure": "missing_native_run", "execution_permitted": False}
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as error:
        result = {"identity": "UNKNOWN", "failure": type(error).__name__, "execution_permitted": False}
    print(json.dumps(result))
    return 0 if result["identity"] == "verified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
