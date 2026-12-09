"""Cursor and due work share the existing private checkpoint."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import closing
import hashlib
import heapq
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import time

from .managed import CLOSED_JOB, _uuid
from .observe import Unverified, digest, require, reconcile
from .projects import handle

# Historical single-write pilots have no path back to the writer.
ARCHIVE = {"t5-clou158-20261209-01", CLOSED_JOB}


class MeasuredReader:
    """Never emit credentials, request text, raw exceptions or the original job ID."""

    def __init__(self, source, durations):
        self.source = source
        self.durations = durations

    def __getattr__(self, name):
        method = getattr(self.source, name)
        if name not in ("approval", "delivery", "claimed", "runs"):
            return method

        def measured(*args):
            start = time.monotonic()
            try:
                return method(*args)
            finally:
                self.durations[name] = self.durations.get(name, 0) + round((time.monotonic()-start)*1000)
        return measured


def _check(row, root, registry, source_for, inbox, connect, routing, incomplete, read_only, trace):
    key, expected, raw, prior, project, last_mode, _, submitted = row
    started = time.monotonic()
    timings = {}
    mode = last_mode or "unmanaged"
    facts, stage, reason = None, prior, None
    attempted_report = False
    registered = None

    def scoped(source, job_id, effective):
        # The transport compares the unmodified registration to the live file.
        # Cursor and pilot selection are local to this sweep, never write grants.
        require(effective["mode"] == registered["mode"] and effective["mode"] in ("managed", "drain"),
                "cutover_changed")
        call = connect(source, job_id, registered)

        def operation(service, tool, arguments):
            nonlocal attempted_report
            if tool == "publish_result":
                attempted_report = True
            return call(service, tool, arguments)
        return operation

    try:
        old = json.loads(raw)
        snap = inbox.mail("job", key, project_hint=project) if project else inbox.mail("job", key)
        timings["job"] = round((time.monotonic()-started)*1000)
        job = snap["job"]
        require(job["job_id"] == key and digest(job["payload"]) == expected == job["payload_hash"], "job_mismatch")
        require(project is None or job["payload"]["target"]["project_id"] == project, "project_changed")
        require(job["latest_result_version"] >= old.get("version", 0), "version_regression")
        project = job["payload"]["target"]["project_id"]
        require(isinstance(project, str), "invalid_project")
        if key in ARCHIVE:
            mode = "observe"
            reader = MeasuredReader(source_for(project), timings)
            facts, stage = reconcile(reader, key, expected, old, snapshot=snap)
            require(stage == "matched", "historical_conflict")
        else:
            registered = policy = (registry.lookup(project, key, job['payload'].get('request_id')) if hasattr(registry, "lookup")
                                   else registry.get(project))
            require(policy is not None, "unmanaged_project")
            mode = policy["mode"]
            # Pilot exceptions never enroll the entire project. Previously
            # drained jobs keep their own gate even when a new pilot starts.
            pilots = policy.get("pilot_jobs")
            if mode == "observe" and pilots and pilots.get(key) == expected:
                mode = "drain"
            if "standard" in policy:
                # The event cursor is from Mailbox, never supplied by the sender.
                # A previous pilot remains read-only even in an enrolled project.
                if key in (pilots or {}):
                    require(pilots[key] == expected, "pilot_changed")
                    mode = "drain"
                    policy = dict(policy, mode="observe")
                    policy.pop("standard")
                else:
                    policy = dict(policy, submission_cursor=submitted)
                    policy.pop("pilot_jobs", None)
            elif pilots is not None and pilots.get(key) != expected:
                mode = "drain" if last_mode == "drain" else "observe"
                policy = dict(policy, mode="observe")
            if read_only:
                require(snap["results"], "report_unconfirmed")
            if read_only or (incomplete and mode == "managed"):
                policy = dict(policy, mode="observe")
            reader = MeasuredReader(source_for(project), timings)
            if "delegation_id" in policy:
                require(job["payload"]["action"] == "business.approval-relay"
                        and job["payload"]["request_id"].startswith("t5-standard-")
                        and job["payload"]["endpoint"] == "accepted", "outside_workspace_relay")
                reader.source.workspace_grant = registered
            facts = handle(root, routing, reader, snap, policy, scoped)
            stage = facts.pop("stage")
        require(all(facts.get(k) == v for k, v in old.items() if k != "version")
                and facts["version"] >= old.get("version", 0), "regression")
        if prior == "matched":
            require(stage == prior, "closed_changed")
    except Exception as exc:
        reason = str(exc) if isinstance(exc, Unverified) else type(exc).__name__
        facts, stage = None, prior
    if registered and "delegation_id" in registered and hasattr(registry, "release"):
        try:
            registry.release(project, key)
        except Exception:
            reason = "workspace_gate_cleanup"
    if trace:
        trace(dict(job_tag=hashlib.sha256(key.encode()).hexdigest()[:12],
                   elapsed_ms=round((time.monotonic()-started)*1000), steps_ms=timings,
                   status=reason or stage, receipt_only=read_only))
    return facts, stage, reason, project if isinstance(project, str) else None, mode, attempted_report


def sweep(root, registry, source_for, inbox, connect, routing, *, now=None, budget=175,
          fast_delays=(), trace=None):
    now = int(time.time()) if now is None else now
    end = time.monotonic() + budget
    with (root / "lock").open("a") as lock, closing(sqlite3.connect(root / "state.db")) as db:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, hash TEXT NOT NULL, facts TEXT DEFAULT '{}', stage TEXT, error TEXT)""")
        columns = {row[1] for row in db.execute("PRAGMA table_info(jobs)")}
        for name, kind in (("submission_cursor", "INTEGER DEFAULT 0"),
                           ("due", "INTEGER DEFAULT 0"), ("project", "TEXT"), ("checked", "INTEGER DEFAULT 0"),
                           ("mode", "TEXT"), ("result_cursor", "INTEGER DEFAULT 0"), ("first_seen","INTEGER DEFAULT 0"), ("quick","INTEGER DEFAULT 0")):
            if name not in columns:
                db.execute(f"ALTER TABLE jobs ADD COLUMN {name} {kind}")
        cursor = db.execute("PRAGMA user_version").fetchone()[0]
        page = inbox.mail("events", str(cursor))
        with db:
            for event in page["events"]:
                require(type(event["cursor"]) is int and event["cursor"] > cursor, "cursor")
                cursor, key = event["cursor"], event["job_id"]
                if not key.startswith("t5-"):
                    continue
                if event["event_type"] == "JOB_PERSISTED":
                    db.execute("INSERT OR IGNORE INTO jobs(id,hash,first_seen,submission_cursor) VALUES(?,?,?,?)",
                               (key, event["data"]["payload_hash"], now, cursor))
                db.execute("UPDATE jobs SET due=0 WHERE id=?", (key,))
                if event["event_type"] == "RESULT_REPORTED":
                    db.execute("UPDATE jobs SET result_cursor=? WHERE id=?", (cursor,key))
            require(cursor == page["next_cursor"] and cursor < 2**31, "cursor")
            db.execute(f"PRAGMA user_version={cursor}")
        if hasattr(registry, "refresh"):
            registry.refresh(cursor, not page["has_more"])
        due = db.execute("""SELECT id,hash,facts,stage,project,mode,quick,submission_cursor FROM jobs WHERE due<=?
                            ORDER BY CASE WHEN stage='matched' AND error IS NULL THEN 1 ELSE 0 END,
                            checked,due,id""", (now,)).fetchall()
        # Only the owner thread updates the cursor and job status. A slow project
        # cannot stop a second worker from persisting an unrelated completion.
        queue = [(0, index, row, False) for index, row in enumerate(due)]
        pending = {}
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="handoff") as pool:
            while pending or queue:
                clock = time.monotonic()
                if clock >= end:
                    queue.clear()
                while queue and len(pending) < 2 and queue[0][0] <= clock:
                    _, index, row, readonly = heapq.heappop(queue)
                    future = pool.submit(_check, row, root, registry, source_for, inbox, connect,
                                         routing, page["has_more"], readonly, trace)
                    pending[future] = (index, row, readonly)
                until = max(0, queue[0][0]-clock) if queue and len(pending) < 2 else None
                if not pending:
                    if until:
                        time.sleep(until)
                    continue
                finished, _ = wait(pending, timeout=until, return_when=FIRST_COMPLETED)
                for future in finished:
                    index, row, readonly = pending.pop(future)
                    key, expected, raw, prior, _, _, quick, submitted = row
                    facts, stage, error, project, mode, attempted = future.result()
                    if facts is not None:
                        raw = json.dumps(facts)
                    # A lost publish acknowledgement may only be read back during
                    # this sweep. Any further write must wait for a fresh sweep.
                    readonly = readonly or attempted
                    follow = (mode in ("managed", "drain") and not page["has_more"]
                              and quick < len(fast_delays) and stage != "matched"
                              and (readonly or (stage == "delivered" and error in (None, "run_not_completed"))))
                    after = time.monotonic() + fast_delays[quick] if follow else end
                    if after < end:
                        quick += 1
                        next_row = (key, expected, raw, stage, project, mode, quick, submitted)
                        heapq.heappush(queue, (after, index, next_row, readonly))
                    with db:
                        db.execute("""UPDATE jobs SET error=?,facts=?,stage=?,project=?,mode=?,due=?,checked=?,
                                      quick=? WHERE id=?""",
                                   (error, raw, stage, project, mode,
                                    now+(86400 if stage == "matched" and not error else 300), now, quick, key))
        return summarize(db, page, cursor, now)


def summarize(db, page, cursor, now):
    stages, exceptions, latest = {}, [], None
    coverage = dict(managed=0, observe=0, drain=0, unmanaged=0)
    for key, raw, stage, error, project, mode, due, seen in db.execute(
            "SELECT id,facts,stage,error,project,mode,due,first_seen FROM jobs ORDER BY result_cursor,rowid"):
        facts = json.loads(raw)
        coverage[mode if mode in coverage else "unmanaged"] += 1
        if error or not stage or due <= now:
            stage = "review"
        stages[stage] = stages.get(stage, 0) + 1
        if stage == "matched":
            latest = dict(job_id=key, **{k:facts[k] for k in ("event_id","version","result_hash")})
        elif stage in ("review","pending") or (seen and now-seen >= 3600):
            kind = {"pending":"decision", "review":"review"}.get(stage,"coordinate")
            exceptions.append(dict(job_id=key, project_id=project, kind=kind))
    return dict(cursor=cursor, events=len(page["events"]), stages=stages, coverage=coverage,
                latest=latest, exceptions=[x for x in exceptions[:15] if _uuid(x["project_id"])],
                attention=[x["job_id"] for x in exceptions[:15]],
                truncated=len(exceptions)>15 or any(not _uuid(x["project_id"]) for x in exceptions), has_more=page["has_more"], invocation=os.getenv("INVOCATION_ID"),
                release=Path(__file__).resolve().parents[1].name)
