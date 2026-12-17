"""Windows managed endpoint for the original Fanren supervised SSH audio route."""

import argparse
from datetime import datetime
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ENTRY = Path(__file__).resolve()
sys.path.insert(0, str(HERE))  # This entry and its sibling modules are installed together by the host publisher.
from audio_speed_slots import action_key, request_ticket, valid_uuid, verify_ticket_reply

BRIDGE_SHA = "45901b3b7899c106d1848cf9b2056e67c1b7f2f54c369ee13e206f6d311e7ec7"
REQUEST = b"FANREN_AUDIO_SPEED_REQUEST_V1 "
RESPONSE = b"FANREN_AUDIO_SPEED_RESPONSE_V1 "
WINDOW_MARKER = "FANREN-GPU-WINDOW-V1"
RESOURCE = "win-work/GPU0"
ERRORS = (KeyError, ValueError, TypeError, OSError, RuntimeError, AttributeError, IndexError, sqlite3.Error,
          subprocess.SubprocessError)


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def pinned(path, digest):
    data = path.read_bytes()
    need(sha256(data).hexdigest() == digest, "installed supervisor or authority bridge pin changed")
    module = module_from_spec(spec_from_file_location(path.stem, path))
    exec(compile(data, str(path), "exec"), vars(module))
    return module


def transport(path):
    path = Path(path)
    need(path.is_absolute(), "use the installed original authority bridge")
    bridge = pinned(path, BRIDGE_SHA)
    bridge.REQUEST, bridge.RESPONSE = REQUEST, RESPONSE
    return bridge


def timestamp(value):
    dt = datetime.fromisoformat(value)
    need(dt.utcoffset() is not None, "native time requires an explicit timezone")
    return dt


def immutable(row):
    return (not row.get("deleted_at") and row["revision"] == 1
            and timestamp(row.get("updated_at") or row["created_at"]) == timestamp(row["created_at"]))


def marker(site, window_id):
    need(valid_uuid(window_id), "the dispatch must bind the original GPU handoff comment")
    return (f'FANREN-AUDIO-SPEED-V1 {site["registration_id"]} r{site["target_revision"]} '
            f'{site["slot_id"]} {site["run_id"]} {window_id}')


def bind_owner(bridge, policy, site, note, run, window_id):
    bridge.ISSUE, bridge.OWNER = site["issue_id"], policy["owner_id"]
    bridge.authorize(note, run, site["comment_id"], site["run_id"], marker(site, window_id))
    need(immutable(note), "dispatch must be the original unedited owner comment")


def win_exchange(bridge, site):
    query = request_ticket(site)
    sys.stdout.buffer.write(bridge.frame(REQUEST, query))
    sys.stdout.buffer.flush()
    return query, bridge.read_response()


def site_args(args, policy):
    site = dict(workspace_id=policy["workspace_id"], project_id=policy["project_id"], issue_id=args.issue,
                registration_id=args.registration, target_revision=args.revision, slot_id=args.slot)
    action_key(site)
    return site


def win_main(args, policy, bridge):
    if args.action == "probe":
        query, reply = win_exchange(bridge, {"mode": "probe"})
        need(reply == {"request": query, "probe": True}, "bad read-only probe reply")
        print(json.dumps({"probe": "ok", "bridge_sha256": BRIDGE_SHA, "ticket_read": False, "gpu": False}))
        return 0
    from audio_speed_supervisor import Supervisor
    site = site_args(args, policy)
    supervisor = Supervisor(policy, site)
    if args.action == "check":
        result = supervisor.check()
    elif args.action == "_worker":
        supervisor.worker()
        return 0
    else:
        need(not sys.stdin.isatty() and not sys.stdout.isatty(),
             "execution requires the original non-PTY SSH channel")
        need(valid_uuid(args.run) and valid_uuid(args.comment), "expected original Run and dispatch comment UUID")
        expected = dict(site, run_id=args.run, comment_id=args.comment)

        def read():
            query, reply = win_exchange(bridge, expected)
            need(set(reply) == {"request", "ticket", "window", "comment", "run"}, "unexpected authority frame")
            ticket = verify_ticket_reply(query, reply)
            window = ticket["window"]
            bind_owner(bridge, policy, expected, reply["comment"], reply["run"], window["window_id"])
            need(ticket["producer_id"] == policy["owner_id"] and window["resource"] == RESOURCE
                 and (window["issue_id"], window["registration_id"], window["target_revision"]) ==
                 (site["issue_id"], site["registration_id"], site["target_revision"])
                 and site["slot_id"] in window["slot_ids"] and valid_uuid(window["window_id"]),
                 "native producer or scheduling evidence differs from the exact original claim")
            return ticket

        result = supervisor.submit(expected, read)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] not in ("reconcile", "terminal_rejected") else 2


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("peer", choices=("win",))
    p.add_argument("action", choices=("probe", "check", "run", "_worker"))
    p.add_argument("issue", nargs="?")
    p.add_argument("registration", nargs="?")
    p.add_argument("revision", nargs="?", type=int)
    p.add_argument("slot", nargs="?")
    p.add_argument("comment", nargs="?")
    p.add_argument("--run")
    args = p.parse_args(argv)
    try:
        need(sys.flags.isolated and sys.dont_write_bytecode, "use managed Python with -I -B")
        policy = json.loads((HERE / "audio-speed-bridge.json").read_text(encoding="utf-8"))
        need(args.action == "probe" or all((args.issue, args.registration, args.revision, args.slot)),
             "provide the original issue and slot")
        bridge = transport(policy["authority_bridge"]) if args.action in ("probe", "run") else None
        return win_main(args, policy, bridge)
    except ERRORS as exc:
        print(f"Windows bridge refused: {type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
