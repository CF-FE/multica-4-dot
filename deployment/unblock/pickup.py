"""One workspace pass under the existing multica-unblock service account."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent
CATALOG = Path("/etc/multica-unblock/cases.json")
SETTINGS = Path("/etc/multica-unblock/pickup.json")
DATABASE = Path("/var/lib/multica-unblock/checkpoints.sqlite3")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["preview", "tick"])
    args = parser.parse_args()
    sys.path.insert(0, str(ROOT / "app"))
    from unblock.__main__ import registrations
    from unblock.pickup import sweep

    settings = SETTINGS.read_bytes()
    catalog = CATALOG.read_bytes()
    cases = registrations(CATALOG, require_live_appointments=True)
    directory = json.loads(catalog)
    # The workspace keeps its connection even if every legacy case is retired.
    bindings = [dict(p["defaults"], appointment_ssh_config=directory["appointment_ssh_config"])
                for p in directory["projects"]]

    def current():
        return (SETTINGS.read_bytes() == settings and CATALOG.read_bytes() == catalog
                and Path(__file__).resolve().parent == ROOT)

    if not current():
        raise ValueError("configuration changed")
    key = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "operator-pat").read_text().strip()
    if not key.startswith("mul_"):
        raise ValueError("operator unavailable")
    os.environ["MULTICA_UNBLOCK_ACCESS_TOKEN"] = key
    result = sweep(json.loads(settings), cases, DATABASE, datetime.now(timezone.utc),
                   applying=args.mode == "tick", guard=current, connections=bindings, release=ROOT.name)
    result["release"] = ROOT.name
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("pickup: check failed (" + type(exc).__name__ + ")", file=sys.stderr)
        sys.exit(2)
