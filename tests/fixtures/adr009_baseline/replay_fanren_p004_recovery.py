"""Replay CLOU-123 P004 using exported Multica evidence. Only fetch uses the network."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

WORKSPACE = "e25be43b-82b6-419d-9085-bb5c5700b1af"
ISSUE = "01a22d2f-8b1c-7d59-84fa-c09b81e2f8f5"
REVIEW = "01a245b3-aa0b-7416-a4c9-aa690cb0a31e"
ALLOW = "01a24658-dd19-79ea-9caa-54a63bfbb78e"
TRIGGER = "01a24659-f6b6-7f11-b810-d545cc5a28c5"
RETURN = "01a2465f-418e-7c02-bd08-5e1f4aba1e82"
SLOT = "T004_000_033"
ATTEMPT = SLOT + "-fresh2"
WAV = "11-08_T004_000_033-fresh2.Dylan.rerecord.raw.wav"
DIGEST = "b1836e4cf567045debc8afc228b01481dcfc0f5625268aee5c14ed66e51819dd"
FILES = {
    "before": "01a2454d-b789-7563-9c6f-2072e6417610",
    "after": "01a2465f-40d7-7ed9-b1f0-b6e149b030ba",
    "wav": "01a24478-af26-7580-aac8-06a242edfdef",
    "receipt": "01a2465f-4115-7699-8655-c6d808ae810a",
}


def read(path):
    return json.loads(Path(path).read_bytes())


def check(ok, message):
    if not ok:
        raise ValueError(message)


def fetch(folder):
    folder.mkdir(parents=True, exist_ok=True)
    cli = ["multica", "--workspace-id", WORKSPACE]
    for name, attachment in FILES.items():
        dest = folder / name
        dest.mkdir(exist_ok=True)
        subprocess.run([*cli, "attachment", "download", attachment, "-o", dest], check=True)
    thread = subprocess.check_output([*cli, "issue", "comment", "list", ISSUE,
                                      "--thread", RETURN, "--full", "--output", "json"])
    runs = subprocess.check_output([*cli, "issue", "runs", ISSUE, "--output", "json"])
    for name, rows in [("thread", [r for r in json.loads(thread)
                                  if r["id"] in {REVIEW, ALLOW, TRIGGER, RETURN}]),
                       ("runs", [r for r in json.loads(runs) if r["trigger_comment_id"] == TRIGGER])]:
        (folder / (name + ".json")).write_text(json.dumps(rows, ensure_ascii=False))


def checkpoint(folder):
    # Only events visible at the first cut. No adoption receipt or later Run result here.
    comments = {r["id"]: r for r in read(folder / "thread.json")}
    review, allow, trigger = [comments[k] for k in (REVIEW, ALLOW, TRIGGER)]
    check(all(c["issue_id"] == ISSUE for c in (review, allow, trigger)), "wrong issue")
    check(allow["parent_id"] == REVIEW and allow["author_type"] == "member"
          and "就放行" in allow["content"] and trigger["parent_id"] == ALLOW, "release thread")
    check(DIGEST in review["content"] and DIGEST in trigger["content"]
          and ATTEMPT in trigger["content"], "release scope")
    check(hashlib.sha256((folder / "wav" / WAV).read_bytes()).hexdigest() == DIGEST, "WAV")
    run, = [r for r in read(folder / "runs.json")
            if r["issue_id"] == ISSUE and r["trigger_comment_id"] == TRIGGER]
    check(run["agent_id"] in trigger["content"] and bool(run["started_at"]), "owner handoff")
    return {"issue": ISSUE, "slot": SLOT, "sha": DIGEST, "run": run["id"], "approval": ALLOW}


def resume(db, index, interrupt=False):
    intent, = db.execute("select intent from todo").fetchone()
    job = json.loads(intent)
    check(index["issue_id"] == job["issue"], "wrong index")
    matches = [r for r in index["pieces"] if r["source_slot"]["id"] == job["slot"]]
    missing = [r["source_slot"] for r in index["unresolved"]]
    if len(matches) == 1 and matches[0]["sha256"] == job["sha"] and job["slot"] not in missing:
        if interrupt:
            os._exit(71)  # The executor committed. Local acknowledgement has not.
        with db:
            db.execute("update todo set done=1 where done=0")
        return {"action": "scan_remaining", "missing": missing}
    if not matches and job["slot"] in missing:
        if interrupt:
            os._exit(71)  # Registration already started. Its result is still outstanding.
        return {"action": "follow_registration", "run": job["run"]}
    return {"action": "reconcile_slot", "slot": job["slot"]}


def worker(dbfile, indexfile, mode):
    with sqlite3.connect(dbfile) as db:
        view = read(indexfile)
        print(json.dumps(resume(db, view, interrupt=mode == "interrupt")))


def replay(folder):
    intent = checkpoint(folder)
    before, after = [folder / name / "audio-index.json" for name in ("before", "after")]
    old, new = read(before), read(after)
    receipt = read(folder / "receipt" / "p004-adoption.json")
    run, = [r for r in read(folder / "runs.json") if r["id"] == intent["run"]]
    returned, = [c for c in read(folder / "thread.json") if c["id"] == RETURN]
    check(run["started_at"] < returned["created_at"] < run["completed_at"]
          and returned["source_task_id"] == run["id"], "registration timeline")
    pieces = {row["source_slot"]["id"]: row for row in new["pieces"]}
    check(len(old["pieces"]) == 40 and len(new["pieces"]) == len(pieces) == 41, "40 -> 41")
    check([r for r in new["pieces"] if r["source_slot"]["id"] != SLOT] == old["pieces"]
          and [r for r in old["unresolved"] if r["source_slot"] != SLOT] == new["unresolved"],
          "unexpected delta outside P004")
    check(pieces[SLOT]["adoption"] == receipt and receipt["authorization_comment_id"] == ALLOW
          and receipt["registration_run_id"] == intent["run"] and receipt["wav_sha256"] == DIGEST,
          "oracle: adopted file / registration")
    missing = [r["source_slot"] for r in new["unresolved"]]
    check(len(missing) == 12 and {"T005_000_046", "T011_000_020"} <= set(missing), "open work")
    for cut, visible in [("未入账", before), ("已入账", after)]:
        with TemporaryDirectory() as temp:
            path = Path(temp) / "todo.db"
            with sqlite3.connect(path) as db:
                db.execute("create table todo(intent text, done integer)")
                db.execute("insert into todo values (?, 0)", (json.dumps(intent),))
            command = [sys.executable, str(Path(__file__).resolve()), "_worker", str(path)]
            crash = subprocess.run([*command, str(visible), "interrupt"])
            check(crash.returncode == 71, "failed to interrupt")
            with sqlite3.connect(path) as db:
                check(db.execute("select done from todo").fetchone() == (0,), "early ack")
            # The original executor's 21:22:57 receipt arrives between snapshots.
            trace = []
            for snapshot in [visible, visible, after, after]:
                action = json.loads(subprocess.check_output([*command, str(snapshot), "resume"]))
                expected = ({"action": "follow_registration", "run": intent["run"]}
                            if snapshot == before else {"action": "scan_remaining", "missing": missing})
                check(action == expected, f"unexpected action: {action}")
                trace.append(action["action"])
                with sqlite3.connect(path) as db:
                    check(db.execute("select done from todo").fetchone() == (int(snapshot == after),),
                          "local todo disagrees with observed index")
            print(cut, " -> ".join(trace))

    # Same 41/53 total and correct slot, different audio. Total alone must not close P004.
    pieces[SLOT]["sha256"] = "0" * 64
    with sqlite3.connect(":memory:") as db:
        db.execute("create table todo(intent text, done integer)")
        db.execute("insert into todo values (?, 0)", (json.dumps(intent),))
        check(resume(db, new)["action"] == "reconcile_slot"
              and db.execute("select done from todo").fetchone() == (0,), "wrong WAV accepted")
    print("错件对照：仅核对 P004；两条正常轨迹均无重录、新派工或重复采用动作。")


if __name__ == "__main__":
    if sys.argv[1:2] == ["_worker"]:
        worker(*sys.argv[2:])
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("mode", choices=["fetch", "replay"])
        parser.add_argument("folder", type=Path)
        args = parser.parse_args()
        (fetch if args.mode == "fetch" else replay)(args.folder)
