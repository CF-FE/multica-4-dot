"""Install the Mac-only continuation check at the existing ticket callback."""

import argparse
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "production_cycle"))
from install import ROOT, check, put, read

BASE = "bdad9b9aea5d2d2753ae0dac62306b2b1213e2a5ed382fc464210d353edda280"
OLD = "36d11d99bbeb61b1b37a46a1ba5410ccb793565c5c151c8e961b5f259c160840"
REL = "audio-speed-bridge/audio_speed_slots.py"
BACKUP = "audio-speed-bridge/audio_speed_slots.pre-dispatch-guard.py"
ANCHOR = b"    verify_ticket_reply(query, reply)\n    return reply\n"
LOADER = r'''
def repair_admission(expected, ticket):
    if ticket.get("ticket_kind") not in ("managed_speed_renewal", "managed_private_retake"):
        return
    import runpy

    root = Path(__file__).resolve().parents[1]
    try:
        selector = root / "production/active"
        if selector.resolve() != selector:
            raise ValueError("invalid active continuation selector")
        release = selector.read_text(encoding="ascii").strip()
        if release == "@PREVIOUS@":
            return
        if not re.fullmatch(r"[0-9a-f]{64}", release):
            raise ValueError("invalid active continuation release")
        helper = root / "production" / release / "fanren-audio/dispatch_guard.py"
        if helper.resolve() != helper:
            raise ValueError("invalid continuation guard path")
        runpy.run_path(str(helper))["verify"](root, expected)
    except (OSError, KeyError, UnicodeError, ValueError) as exc:
        raise ValueError("audio repair admission missing or stale; use the original audio-cycle resume") from exc


'''.lstrip()


def patched(original):
    check(sha256(original).hexdigest() in (BASE, "bd0c423b629127187d5588c9f982062ef3290f0d37f261118b0f4d862f69c78c"), "Mac speed slot baseline changed")
    check(original.count(ANCHOR) == 1 and original.count(b"def answer_ticket(") == 1,
          "Mac callback anchor changed")
    output = original.replace(ANCHOR, b"    verify_ticket_reply(query, reply)\n"
                              b"    repair_admission(expected, ticket)\n    return reply\n")
    output = output.replace(b"def answer_ticket(", LOADER.replace("@PREVIOUS@", OLD).encode("ascii")
                            + b"def answer_ticket(")
    compile(output, REL, "exec")
    return output


def busy(root):
    operations = ("cover_decision.py", "audio_cycle.py", "audio_speed_bridge.py mac run",
                  "/production_cycle/entry.py", "recover_decision.py")
    running = subprocess.check_output(["/bin/ps", "-axo", "args="], text=True)
    return any(str(root) + "/" in line and any(name in line for name in operations)
               for line in running.splitlines())


def deploy(root, action):
    check(action in ("install", "verify", "rollback"), "invalid guard installer action")
    path, backup = root / REL, root / BACKUP
    production = root / "production"
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(production / ".lock", flags)
    with os.fdopen(fd, "rb") as lock:
        check(stat.S_ISREG(os.fstat(lock.fileno()).st_mode), "invalid production lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pointer = read(production / "active")
        check(root.resolve() == root and production.resolve() == production, "linked production directory")
        active = pointer.decode("ascii").strip()
        check(re.fullmatch(r"[0-9a-f]{64}", active), "invalid production selector")
        now = read(path)
        original = read(backup) if backup.exists() else now
        if sha256(now).hexdigest() == "f6bd98f6a134e502410eca177ac858d8cb325fb2b0015adab2829da54ebe1156":
            check(action == "verify" and sha256(original).hexdigest() == BASE, "do not replace protected writer")
            return dict(active=active, callback=sha256(now).hexdigest(), guarded=True)
        new = patched(original)
        check(now in (original, new) and stat.S_IMODE(path.stat().st_mode) == 0o600,
              "unrecognized Mac callback or file mode")
        if action != "verify":
            check(active == OLD, "select prior production release before changing the callback")
            check(not busy(root), "active production operation; defer callback change")
            check(read(production / "active") == pointer and read(path) == now,
                  "production changed during callback preflight")
            if action == "install":
                if not backup.exists():
                    put(backup, original)
                if now != new:
                    put(path, new)
            elif now != original:
                put(path, original)
        check(read(path) == (original if action == "rollback" else new), "callback readback differs")
        if action != "rollback":
            check(read(backup) == original, "callback backup lost")
        return dict(active=active, callback=sha256(read(path)).hexdigest(), guarded=action != "rollback")


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "verify", "rollback"))
    try:
        print(json.dumps(deploy(ROOT, parser.parse_args().action), sort_keys=True))
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit("install fanren audio dispatch guard: " + str(exc))
