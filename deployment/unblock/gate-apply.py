"""Apply the fixed SSH request under the existing unblock ledger owner."""

import json
import re
import sys
from pathlib import Path


UUID = rb"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
REQUEST = re.compile(
    rb"wake-gate-v1 (claim|abort|status|complete) (" + UUID + rb") (" + UUID
    + rb") (" + UUID + rb") ([0-9a-f]{64})\n"
)
SETTINGS = Path("/etc/multica-unblock/pickup.json")
CASES = Path("/etc/multica-unblock/cases.json")
DATABASE = "/var/lib/multica-unblock/checkpoints.sqlite3"
REPLIES = {"won", "done", "released", "busy", "pending", "absent"}


def main():
    try:
        match = REQUEST.fullmatch(sys.stdin.buffer.read(200)) if len(sys.argv) == 1 else None
    except OSError:
        print("Wakeup gate unavailable", file=sys.stderr)
        return 1
    if match is None:
        print("Wakeup gate request refused", file=sys.stderr)
        return 64
    action, workspace_id, project_id, issue_id, token = (part.decode("ascii") for part in match.groups())
    sys.path.insert(0, str(Path(__file__).resolve().parent / "app"))
    try:
        from unblock.__main__ import _catalog_object, registrations
        from unblock.wakeup_gate import gate

        if action == "claim":
            settings = json.loads(SETTINGS.read_text(encoding="utf-8"), object_pairs_hook=_catalog_object)
            if (settings["instance_id"] != "tencent" or settings["workspace_id"] != workspace_id
                    or settings["mode"] != "active"
                    or any(case["issue_id"].lower() == issue_id for case in registrations(
                        CASES, require_live_appointments=True))):
                print("busy")
                return 0
        result = gate(DATABASE, action, workspace_id, project_id, issue_id, token, "cloud")
        if result not in REPLIES:
            raise ValueError("unsupported response")
    except Exception:
        # The protocol carries only dispositions. IO and SQLite diagnostics
        # stay local so an unavailable gate cannot be mistaken for a free one.
        print("Wakeup gate unavailable", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
