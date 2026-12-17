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


def check(root, guard, resolve):
    if (root / "audio-speed-runtime/audio_speed_slots.py").exists():
        raise PermissionError("old writer present")
    folder = root / "audio-speed-bridge"
    for name, expected in guard.items():
        live = folder / name
        if not live.is_file() or live.resolve() != live or sha256(live.read_bytes()).hexdigest() != expected:
            raise PermissionError("unverified writer")
    actor, _, bindings = resolve(folder / "guard_writer.py", ACTION)
    if not all(actor.get(k) for k in ("workspace", "project", "issue", "agent", "task")):
        raise PermissionError("missing task context")
    return {"identity": "verified", "action": ACTION, "bindings": len(bindings),
            "slot_sha256": sha256((folder / "audio_speed_slots.py").read_bytes()).hexdigest(),
            "execution_permitted": False}


def native(file, action):
    if not os.getenv("MULTICA_AGENT_ID") or not (
        os.getenv("MULTICA_TASK_ENV_FILE") or (os.getenv("MULTICA_TASK_ID") and os.getenv("MULTICA_TOKEN"))
    ):
        raise PermissionError("missing native Run")
    return runpy.run_path(str(file))["resolve"](action)


def main():
    if sys.platform != "win32":
        raise SystemExit("run on win-work only")
    try:
        result = check(ROOT, DIGESTS, native)
    except (ValueError, KeyError, OSError, TypeError, AttributeError) as error:
        result = {"identity": "UNKNOWN", "failure": type(error).__name__, "execution_permitted": False}
    print(json.dumps(result))
    return 0 if result["identity"] == "verified" else 2


if __name__ == "__main__":
    raise SystemExit(main())
