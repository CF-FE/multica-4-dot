"""Build an immutable, self-contained sweep release from reviewed files only."""
import argparse
import hashlib
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[2]
SOURCES = {
    "pickup.py": "deployment/unblock/pickup.py",
    "gate-apply.py": "deployment/unblock/gate-apply.py",
    "20-workspace-pickup.conf": "deployment/unblock/20-workspace-pickup.conf",
    **{"app/unblock/" + name + ".py": "unblock/" + name + ".py"
       for name in ("__init__", "__main__", "appointment", "model", "ledger", "native",
                    "pickup", "pickup_signals", "continuation", "wakeup_gate")},
    **{"app/mcp/multica_backend/" + name + ".py": "mcp/multica_backend/" + name + ".py"
       for name in ("mailbox", "multica_api", "native_http", "issue_checklist")},
}


def build(dest):
    dest.mkdir(mode=0o700)
    lines = []
    for target, src in sorted(SOURCES.items()):
        output = dest / target
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / src, output)
        lines.append(hashlib.sha256(output.read_bytes()).hexdigest() + "  " + target + "\n")
    manifest = "".join(lines).encode()
    (dest / "SHA256SUMS").write_bytes(manifest)
    print(hashlib.sha256(manifest).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
