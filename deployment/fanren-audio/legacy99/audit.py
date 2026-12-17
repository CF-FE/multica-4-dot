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
    # The old code no longer exists. Preserve the recorded identity and digest.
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
    """Check historical bytes against the sealed manifest without importing code."""
    originals = {sha: BASE + name for name, sha in HISTORY.values()}
    records = {}
    for group in HISTORY:
        for path in sorted((root/"clou99-0904"/group).glob("*/request.json")):
            folder = path.parent
            label = folder.relative_to(root).as_posix()
            request = json.loads(path.read_bytes())
            verify_history(request, group, folder.name, originals)
            terminal = folder/"run.json"
            report = json.loads(terminal.read_bytes())
            job = report["job"]
            if (report["request_sha256"] != digest(path.read_bytes()) or
                    report["run_id"] != request["run_id"] or report["api_action"] != request["api_action"]
                    or job["own_job_active_processes_after"] != 0 or not job["finished_utc"]):
                raise ValueError("unreconciled original: " + label)
            row = dict(request=report["request_sha256"],terminal=digest(terminal.read_bytes()),
                       exit=job["actual_exit_code"])
            if not row["exit"]:
                evidence = folder/"wave.json"
                wave = json.loads(evidence.read_bytes())
                wav, = folder.glob("*.wav")
                if (digest(wav.read_bytes()) != wave["sha256"] or wav.stat().st_size != wave["bytes"]
                        or wave.get("api_action", report["api_action"]) != report["api_action"]):
                    raise ValueError("audio changed: "+label)
                row.update(wav=wave["sha256"],metadata=digest(evidence.read_bytes()))
            elif list(folder.glob("*.wav")) or (folder/"wave.json").exists():
                raise ValueError("unresolved failed output: "+label)
            records[label]=row
    if len(records)!=18 or sum(bool(r["exit"]) for r in records.values())!=1:
        raise ValueError("changed history coverage")
    return records


if __name__ == "__main__":
    data = audit(Path(sys.argv[1]))
    if data != json.loads(Path(__file__).with_name("receipts.json").read_bytes()):
        raise SystemExit("receipt manifest mismatch")
    print(json.dumps({"checked":len(data),"successful":17,"failed":1,"generated":0}))
