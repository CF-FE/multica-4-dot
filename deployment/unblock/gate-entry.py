#!/usr/bin/python3 -I
"""Restricted login shell for the Multica Backend wakeup writer."""

import os
import re
import subprocess
import sys


SHELL = "/usr/local/sbin/multica-wakeup-gate"
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
REQUEST = rf"wake-gate-v1 (?:claim|abort|status|complete) {UUID} {UUID} {UUID} [0-9a-f]{{64}}"
COMMAND = ("/usr/bin/sudo", "-n", "-u", "multica-unblock", "--", "/usr/bin/python3", "-IB",
           "/opt/multica-unblock/pickup-current/gate-apply.py")
REPLIES = {b"won\n", b"done\n", b"released\n", b"busy\n", b"pending\n", b"absent\n"}


def main():
    request = os.environ.get("SSH_ORIGINAL_COMMAND", "")
    if sys.argv != [SHELL, "-c", SHELL] or re.fullmatch(REQUEST, request) is None:
        print("Wakeup gate request refused", file=sys.stderr)
        return 64
    try:
        result = subprocess.run(
            COMMAND, input=(request + "\n").encode("ascii"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"}, timeout=15, check=False,
        )
        if result.returncode == 0 and result.stdout in REPLIES:
            sys.stdout.buffer.write(result.stdout)
            return 0
    except (OSError, subprocess.SubprocessError):
        pass
    print("Wakeup gate unavailable", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
