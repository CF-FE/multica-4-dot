"""Update existing Win Hindsight skill files from a reviewed local stage on win-work."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile


def update(stage, backup_root, apply):
    home = Path.home()
    plain = stage / "shared/hindsight-memory"
    targets = [
        (plain, Path("D:/Hindsight/skills/hindsight-memory")),
        (plain, home / ".omp/agent/skills/hindsight-memory"),
        (stage / "multica/hindsight-memory", home / ".kimi-code/skills/hindsight-memory"),
    ]
    hermes = Path(os.environ["LOCALAPPDATA"]) / "hermes"
    if (hermes / ".hermes-update-in-progress").exists():
        raise RuntimeError("Wait for Hermes update to finish")
    targets.append((stage / "hermes/hindsight-memory", hermes / "skills/hindsight-memory"))
    changes = []
    for src, target in targets:
        for p in src.rglob("*"):
            if not p.is_file():
                continue
            dst = target / p.relative_to(src)
            if dst.is_symlink() or dst.resolve() != dst.absolute():
                raise ValueError(f"Unexpected link {dst}")
            old = dst.read_bytes()
            new = p.read_bytes()
            if old == new:
                continue
            if dst.name not in ("SOURCE.json", "SKILL.md"):
                raise ValueError(f"Separate review required: {dst}")
            expected = ("62dd414410be62f8beb3a5734c8dc882f2279382a06467a32f0ed981a9914267"
                        if dst.name == "SOURCE.json" else
                        "d2aae91cddf1568c5e62a3ddb3005f63fd16376c85b97e2338aea12f013e18bd"
                        if src == plain else
                        "a7a79c9323ce26782b1ac3598b626f6a320ff574524f2ed60975bf98340e1053"
                        if src.parent.name == "hermes" else
                        "48a41456dd14e464ecc35a86b61b954909b63ce93beb4da886a34da25d8ad1ea")
            if sha256(old).hexdigest() != expected:
                raise ValueError(f"Unexpected source version: {dst}")
            changes.append((dst, old, new))
        if sha256((src / "SKILL.md").read_bytes()).hexdigest() != json.loads(
                (src / "SOURCE.json").read_bytes())["adapted_sha256"]:
            raise ValueError("Staged hash mismatch")
        print(target, sha256((src / "SKILL.md").read_bytes()).hexdigest())
    print("changes", len(changes))
    if not (apply and changes):
        return
    backup = backup_root / datetime.now(timezone.utc).strftime("skills-%Y%m%dT%H%M%SZ")
    backup.mkdir(parents=True, exist_ok=False)
    print("Backup", backup, flush=True)
    for dst, old, _ in changes:
        copy = backup.joinpath(*dst.parts[1:])
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(dst, copy)
        if copy.read_bytes() != old:
            raise RuntimeError(f"Backup mismatch: {dst}")
    for dst, old, new in sorted(changes, key=lambda row: row[0].name == "SKILL.md"):
        if dst.read_bytes() != old:
            raise RuntimeError(f"Changed after preview: {dst}")
        with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as f:
            f.write(new)
        os.replace(f.name, dst)
        if dst.read_bytes() != new:
            raise RuntimeError(f"Readback mismatch: {dst}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path)
    parser.add_argument("--backup-root", type=Path, default=Path.home()/".multica/ops-backups")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Run on the intended Windows host")
    update(args.stage, args.backup_root, args.apply)
