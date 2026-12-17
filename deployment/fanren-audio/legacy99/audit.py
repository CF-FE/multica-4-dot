"""Offline CLOU-99 source-pin inventory. No model import, writes or invocation of old code."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from uuid import UUID

BASE = "clou99-0904/tools/"
ORIGINALS = {
    BASE + "casting_proposals.py": "fea98196e4776522a653979fbb346c96d3a495b676f6f542043475f9f40bcbda",
    BASE + "dialogue_continuation.py": "645b032d80abc1d4109b69b6ca9a0ef43aea5cb4ad7d5df687a905162656a939",
}
HISTORY = {
    "casting-proposals-r2": ("casting_proposals.py", ORIGINALS[BASE + "casting_proposals.py"]),
    "dialogue-continuation-r2": ("dialogue_continuation.py", ORIGINALS[BASE + "dialogue_continuation.py"]),
    "020-reuse-dylan-r2": ("reuse020.py", "46336a164ba4f11bf7e6873cc55024d30048ccb14b67bc71250dc41e610c59f8"),
    "020-serial-r2-01": ("serial020.py", "e8b1c83c4040ca37e11ec982d18cecc13d942381ab6d508f4dbc53859e25f764"),
    "020-uncle-fu-r2-01": ("uncle020.py", "e95e5ce567c27e72b20fcc192061ab2cc78d59382cab5260f42eff3370b4f9c6"),
    "024-026-dylan-r2": ("finish99.py", "b37d6cae92edc3faa4f9d105064227c5329225a3e4003eb534f0c1daac26bf46"),
}
PIN = re.compile(rb"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])")


def digest(body):
    return sha256(body).hexdigest()


def closure(files, pins):
    for name, expected in pins.items():
        if digest(files[name]) != expected:
            raise ValueError("changed original: " + name)
    refs = {name: {h.decode() for h in PIN.findall(body)} for name, body in files.items()}
    linked = set(pins.values())
    direct = sorted(name for name, ids in refs.items() if ids & linked)
    reached = set(pins)
    while True:
        more = {name for name, ids in refs.items() if ids & linked} - reached
        if not more:
            return direct, sorted(reached)
        reached.update(more)
        linked.update(digest(files[name]) for name in more)


def verify_history(row, group, slot, originals):
    # Original bytes remain passive evidence. Never execute them or replace a digest in a receipt.
    name, expected = HISTORY[group]
    if originals[expected] != BASE + name or row["adapter_sha256"] != expected:
        raise ValueError("wrong historical adapter")
    if name != "casting_proposals.py" and row["casting_adapter_sha256"] != ORIGINALS[BASE + "casting_proposals.py"]:
        raise ValueError("wrong casting original")
    run = str(UUID(row["run_id"]))
    if name in ("casting_proposals.py", "dialogue_continuation.py"):
        action = group.removesuffix("-r2") + "/" + slot + "/generate_custom_voice/1"
    else:
        action = group + "/" + slot + "/1"
    if row["api_action"] != f"{run}/09-04/r2/{action}":
        raise ValueError("wrong operation identity")
    return BASE + name


def audit(root):
    files = {f.relative_to(root).as_posix(): f.read_bytes() for f in root.glob("clou*/tools/*.py")}
    direct, reached = closure(files, ORIGINALS)
    originals = {digest(files[name]): name for name in reached}
    components = [root / "audio-speed-bridge/audio_speed_supervisor.py",
                  *root.glob("audio-speed-runtime/role-readers/*/role_scopes.json"),
                  *root.glob("clou*/tools/*.json")]
    locks = {}
    for path in components:
        refs = {originals[h.decode()] for h in PIN.findall(path.read_bytes()) if h.decode() in originals}
        if refs:
            locks[path.relative_to(root).as_posix()] = sorted(refs)
    history = {}
    for path in (root / "clou99-0904").glob("*/*/request.json"):
        row = json.loads(path.read_bytes())
        if path.parent.parent.name in HISTORY:
            source = verify_history(row, path.parent.parent.name, path.parent.name, originals)
            history[source] = history.get(source, 0) + 1
    return dict(scanned=len(files), direct=direct, closure=reached, consumers=locks, history=history,
                switch_allowed=False)


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), sort_keys=True))
