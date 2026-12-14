"""Stop new cover work without touching the shared launchers or existing claims."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from production_cycle.install import ROOT, check, deploy, put, read


def stop_new(root):
    policy = root / "cover/policy.json"
    stopped = read(HERE / "policy.json")
    expected = json.loads(stopped)
    active = json.loads(read(policy))
    check(expected["enabled"] is False and isinstance(active, dict) and type(active.get("enabled")) is bool
          and active == dict(expected, enabled=active["enabled"]), "unreviewed cover policy")
    if active["enabled"]:
        put(policy, stopped)


if __name__ == "__main__":
    if sys.argv[1:] == ["stop-new"]:
        stop_new(ROOT)
    elif sys.argv[1:] == ["verify"]:
        print(json.dumps(deploy(ROOT, "verify"), sort_keys=True))
    else:
        sys.exit("use stop-new or verify here and production_cycle/install.py for shared releases")
