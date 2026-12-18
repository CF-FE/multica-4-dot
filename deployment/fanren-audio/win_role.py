"""One locked claim, only following a live one-use response on the managed SSH session."""
import json
import os
from pathlib import Path
import secrets
import sys
from queue import Queue
from threading import Thread

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from role_first import binding, digest, ready_for_take, require
from role_reader import file, inspect
from role_cast import submit


def receive():
    received = Queue(maxsize=1)
    def read():
        data = bytearray()
        while len(data) <= 16384 and not data.endswith(b"\n"):
            part = os.read(sys.stdin.fileno(), 4096)
            if not part:
                break
            data.extend(part)
        received.put(data)
    Thread(target=read, daemon=True).start()
    data = received.get(timeout=45)
    require(data.endswith(b"\n") and len(data) <= 16384, "missing SSH response")
    return json.loads(data)


def verify_slot(issue, profile, config, frozen, slot):
    role = frozen["character_id"]
    group = profile["groups"][role]

    def verify():
        observed = inspect(issue, profile, config)
        facts = observed["groups"][role]
        chosen = facts["edited"] or facts["raw"]
        reference = group.get("candidate", profile["selection"])
        parent = profile.get("segments", {}).get("parts", {}).get(slot, {}).get("parent", slot)
        require(("segments" not in profile or parent != slot)
                and ready_for_take(profile, group, slot, facts["targets"][parent]) and chosen["status"] == "meets_minimum"
                and chosen["artifact_sha256"] == reference["sha256"] and facts["voice"] == group["voice"]
                and observed["policy_sha256"] == "46084c62a2dc3446a59ffdad695e700645de97541c0bc9133c77f36c93515a8c",
                "native scope or current policy changed")
    verify()


def main(issue):
    require(os.environ.get("SSH_CONNECTION") and not sys.stdin.isatty(), "managed SSH session required")
    config = json.loads(file(HERE/"role_scopes.json", "c310bce282210cdb67fe1bec2772aab704513acc8c15a96842a6c9204028e286"))
    profile = config["episodes"][issue]
    task = receive()
    slot = task["slot_id"]
    frozen = binding(config, issue, slot)
    require(task == dict(frozen, **{k:task[k] for k in ("window_id", "run_id", "dispatch_id")}),
            "unrecognized dispatch")
    def read_live_ticket():
        verify_slot(issue, profile, config, frozen, slot)
        challenge = dict(nonce=secrets.token_hex(32), dispatch=digest(task))
        print(json.dumps(challenge), flush=True)
        reply = receive()
        require(reply["challenge"] == challenge, "changed SSH challenge")
        return reply["ticket"]

    print(json.dumps(submit(task, read_live_ticket), ensure_ascii=True), flush=True)


if __name__ == "__main__":
    main(*sys.argv[1:])

