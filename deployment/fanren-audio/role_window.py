"""Claim and return one GPU0 window through the original 11-05 schedule."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from uuid import NAMESPACE_URL, UUID, uuid5

SCHEDULE = "01a22d2f-80f6-7516-911a-9e61372611bb"
ROOT = "01a2317e-fb14-7d2b-85fa-01318b5b9fdb"
RESOURCE = "win-work/GPU0"
MARKER = "FANREN-GPU-WINDOW-V1"
LOCK = Path.home() / ".config/decision-service/fanren-cover/cycle/locks/role-first-gpu0.lock"
WINDOW = timedelta(minutes=20)
JOB_TIME = timedelta(seconds=185)
COORDS = ("issue_id", "slot_id", "run_id", "registration_id")
STOP = ("returned", "revoked", "cancelled")
FIRST_ISSUE = "01a29102-9ef6-7976-830f-79c2f0d475af"

# One failed planning attempt. Never accept this as a worker return or a recording.
FAILED_WINDOW = "01a29cb0-6947-72c9-b722-319c56a340b1"
FAILED_OWNER = "5e95d31e-f625-4197-be12-71920608e4ed"
FAILED_MEMBER = "e4bbeb4b-52ec-44bd-94c1-0795c376ed05"
FAILED_GRANT_SHA = "b82a04d3cc6e52ce5dd64df961fda84c0205148a08e18b3d8cde472bc28fbe91"
FAILED_MARKER = "FANREN-179-PLAN-FAILED/1"
# SHA256 of canonical [comment, author, source Run, content SHA256] rows on 179,
# in order: locked observation, independent review, project lead's acceptance.
FAILED_REFS = ("01a29cce-17b3-721a-b81e-f34e81f5de38", "01a29cce-d734-7706-b0ba-74fe05e257a5",
               "01a29ccf-22e9-7987-8d66-73c92a9e0292")
FAILED_PROOF = "eb30df00f9572f9c45e0da65fcbdd59be88687b8550801878ad75fc55d7edfe9"


def failure_note():
    require(re.fullmatch("[0-9a-f]{64}", FAILED_PROOF), "missing reviewed failure evidence")
    return ("/note\n\n" + FAILED_MARKER + "\n"
            "T001_000_089 规划失败，已耗 1/1，退出码未知。历史脱离后代未完全排除。"
            "按当前无相关占用且无法续跑解除本次预约，不授权录音。\n"
            f"window={FAILED_WINDOW} grant_sha256={FAILED_GRANT_SHA} evidence_sha256={FAILED_PROOF}\n"
            f"CLOU-179 {' '.join(FAILED_REFS)}")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def uuid(value):
    try:
        parsed = UUID(value)
    except (TypeError, AttributeError, ValueError):
        raise ValueError("invalid native identifier") from None
    require(parsed.int != 0 and str(parsed) == value, "invalid native identifier")
    return value


def slot(value):
    require(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value),
            "invalid schedule slot")
    return value


def instant(value):
    require(isinstance(value, str), "missing GPU window time")
    result = datetime.fromisoformat(value)
    require(result.utcoffset() is not None, "missing GPU window timezone")
    return result


def now():
    return datetime.now(timezone.utc)


def iso(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def payload(body):
    lines = body.strip().splitlines()
    markers = [i for i, line in enumerate(lines) if line == MARKER]
    if not markers:
        return None
    require(len(markers) == 1 and markers[0] < len(lines) - 1, "ambiguous GPU window record")

    def unique(pairs):
        record = dict(pairs)
        require(len(record) == len(pairs), "duplicate GPU window field")
        return record

    record = json.loads("\n".join(lines[markers[0] + 1:]), object_pairs_hook=unique)
    require(isinstance(record, dict) and record.get("resource") == RESOURCE, "foreign GPU window record")
    return record


def immutable(row):
    return (row["issue_id"] == SCHEDULE and not row.get("deleted_at") and row["revision"] == 1
            and row.get("type") == "comment"
            and instant(row.get("updated_at") or row["created_at"]) == instant(row["created_at"]))


def ancestry(row, index):
    seen = set()
    while row is not None and row["id"] not in seen:
        if row["id"] == ROOT:
            return True
        seen.add(row["id"])
        row = index.get(row.get("parent_id"))
    return False


def _terminal(document, original, run, owner, supervisor):
    """Recheck the wire representation, including returns not made by this adapter."""
    require(run == original["run_id"] == original["source_run"]
            and document.get("status") == "returned"
            and all(document.get(k) == original[k] for k in ("issue_id","run_id","registration_id"))
            and original["slots"] == [document.get("slot_id")], "unconfirmed original GPU coordinates")
    fields = {*COORDS,"window_id","resource","status","result"}
    if document.get("result") == "planned":
        require(document["issue_id"]==FIRST_ISSUE and document["slot_id"]=="T001_000_089"
                and document.keys()==fields | {"supervisor_sha256","generation_calls"}
                and type(document["generation_calls"]) is int and document["generation_calls"]==0
                and re.fullmatch("[0-9a-f]{64}",document["supervisor_sha256"])
                and callable(supervisor) and supervisor(owner,dict(document)) is True,
                "missing independent plan closure")
    elif document.get("result") == "complete":
        require(document.keys() == fields | {"job_pid","job_exit","job_active_after","wav_sha256","terminal_sha256"}
                and all(type(document[k]) is int for k in ("job_pid","job_exit","job_active_after"))
                and document["job_pid"] > 0 and document["job_exit"] == document["job_active_after"] == 0
                and all(isinstance(document[k],str) and re.fullmatch("[0-9a-f]{64}",document[k])
                        for k in ("wav_sha256","terminal_sha256")), "unverified GPU terminal")
        require(callable(supervisor) and supervisor(owner,dict(document)) is True,
                "unconfirmed supervisor terminal")
    else:
        require(document.get("result") == "unclaimed"
                and document.keys() == fields | {"generation_calls","job_started","pending","claim_consumed","supervisor_sha256"}
                and type(document["generation_calls"]) is int and document["generation_calls"] == 0
                and all(document[k] is False for k in ("job_started","pending","claim_consumed"))
                and isinstance(document["supervisor_sha256"],str)
                and re.fullmatch("[0-9a-f]{64}",document["supervisor_sha256"])
                and supervisor is not None and supervisor(owner,dict(document)) is True,
                "missing trusted no-generation evidence")


def read_windows(read, binding, *, supervisor=None):
    for key in ("issue_id", "run_id", "registration_id"):
        uuid(binding[key])
    slot(binding["slot_id"])
    return owner_history(read, binding, supervisor=supervisor)


def owner_history(read, binding, *, supervisor=None):
    """Inspect the ledger without inventing a prospective dispatch, slot or Run."""
    for key in ("project_id", "workspace_id", "owner_id"):
        uuid(binding[key])
    schedule = read("issue", "get", SCHEDULE)
    require(schedule["id"] == SCHEDULE and schedule["project_id"] == binding["project_id"]
            and schedule["workspace_id"] == binding["workspace_id"] and not schedule.get("archived_at"),
            "11-05 schedule identity changed")
    rows = read("issue", "comment", "list", SCHEDULE, "--thread", ROOT, "--full")
    index = {row["id"]: row for row in rows}
    require(len(index) == len(rows) and ROOT in index and immutable(index[ROOT]), "incomplete GPU schedule")
    owner = binding["owner_id"]
    events, grants, endings = [], {}, {}
    for row in rows:
        if owner == FAILED_OWNER and FAILED_MARKER in (row.get("content") or ""):
            require(row["parent_id"] == FAILED_WINDOW and immutable(row)
                    and row["author_type"] == "member" and row["author_id"] == FAILED_MEMBER
                    and not row.get("source_task_id") and row["content"] == failure_note(),
                    "invalid planning failure receipt")
            stamp = instant(row["created_at"])
            require(stamp <= now(), "future failure receipt")
            events.append((stamp, uuid(row["id"]), row, None))
            continue
        if (row["author_type"], row["author_id"]) != ("agent", owner):
            continue
        document = payload(row["content"])
        if document is None:
            continue
        require(immutable(row) and ancestry(row, index), "edited or foreign GPU schedule record")
        stamp = instant(row["created_at"])
        require(stamp <= now(), "GPU schedule event has a future creation time")
        events.append((stamp, uuid(row["id"]), row, document))

    for stamp, identifier, row, document in sorted(events):
        if document is None:
            original = grants.get(FAILED_WINDOW)
            require(original and original["issue_id"] == FIRST_ISSUE
                    and index[FAILED_WINDOW]["parent_id"] == ROOT
                    and not original.get("stopped") and not original["conflicts"]
                    and stamp >= original["ends_at"] and grants.keys()-endings.keys() == {FAILED_WINDOW}
                    and sha256(index[FAILED_WINDOW]["content"].encode()).hexdigest() == FAILED_GRANT_SHA,
                    "unverified failed planning grant")
            endings[FAILED_WINDOW] = (identifier, dict(status="failed_plan", evidence=FAILED_PROOF))
            continue
        status = document["status"]
        if status in ("granted", "open"):
            coordinate = {key: uuid(document[key]) for key in ("issue_id", "run_id")}
            if coordinate["issue_id"] == FIRST_ISSUE:
                require(status == "granted" and "registration_id" in document and row["parent_id"] == ROOT,
                        "expected original single-slot GPU grant")
            if status == "granted":
                slots = [slot(document["slot_id"])]
                if "registration_id" in document:
                    coordinate["registration_id"] = uuid(document["registration_id"])
                start, end = (instant(document[k]) for k in ("starts_at", "ends_at"))
                require(row.get("source_task_id") == coordinate["run_id"], "single-slot grant was not signed by that Run")
            else:
                slots = document["slot_ids"]
                require(isinstance(slots, list) and slots and len(set(map(slot, slots))) == len(slots),
                        "invalid slots in managed GPU window")
                coordinate["registration_id"] = uuid(document["registration_id"])
                require(type(document["target_revision"]) is int and document["target_revision"] > 0,
                        "invalid managed GPU revision")
                coordinate["target_revision"] = document["target_revision"]
                start, end = (instant(document[k]) for k in ("not_before", "expires_at"))
            require(start < end and stamp < end, "invalid GPU window interval")
            if "carry" in document:
                from t001_carry import WINDOW as prior, verify_source
                verify_source(index,grants,endings,owner,document,start)
                # A single signed record holds the successor and retires the
                # expired slot together. Never a successful old worker return.
                endings[prior]=(identifier,dict(status="transferred",to=identifier))
            occupied = bool(grants.keys() - endings.keys())
            grants[identifier] = dict(coordinate, id=identifier, slots=slots, starts_at=start, ends_at=end,
                                      conflicts=occupied, source_run=row.get("source_task_id"))
        elif status in (*STOP, "expiry"):
            reference = uuid(document["window_id"])
            original = grants.get(reference)
            if original is None:
                # Older first-piece windows were plain comments. Their machine returns
                # are still bound to the original direct parent in this same history.
                old = index.get(reference)
                require(status == "returned" and old is not None and row["parent_id"] == reference
                        and (old["author_type"], old["author_id"]) == ("agent", owner)
                        and immutable(old) and instant(old["created_at"]) <= stamp
                        and payload(old["content"]) is None, "unknown GPU window return")
                continue
            require(reference not in endings and row["parent_id"] == reference
                    and all(key not in document or document[key] == original.get(key)
                            for key in ("issue_id", "run_id", "registration_id", "target_revision"))
                    and ("slot_id" not in document or document["slot_id"] in original["slots"]),
                    "GPU return does not match its original window")
            if original["issue_id"] == FIRST_ISSUE:
                if status in ("cancelled","revoked"):
                    # A stop alone does not prove that the worker has exited.
                    original["stopped"] = True
                    continue
                if status == "returned":
                    _terminal(document, original, row.get("source_task_id"), owner, supervisor)
            if status == "expiry":
                end = instant(document["expires_at"])
                require(original["starts_at"] < end <= original["ends_at"], "invalid GPU expiry")
                original["ends_at"] = end
            else:
                endings[reference] = (identifier, document)
        else:
            raise ValueError("unknown GPU schedule event")
    return grants, endings


def matches(binding, candidate):
    return (candidate["slots"] == [binding["slot_id"]]
            and all(candidate.get(key) == binding[key] for key in COORDS if key != "slot_id"))


def window(grants, endings, binding):
    ident = uuid(binding["window_id"])
    current = grants.get(ident)
    require(current is not None and matches(binding, current)
            and current["source_run"] == binding["run_id"] and not current.get("stopped"), "GPU window is not bound to the original slot and Run")
    require(set(grants) - set(endings) == {ident} and not current["conflicts"],
            "GPU window was returned or conflicts with another window")
    stamp = now()
    require(current["starts_at"] <= stamp and current["ends_at"] - stamp >= JOB_TIME,
            "GPU window is not open long enough for this Job")
    return dict(id=ident, starts_at=iso(current["starts_at"]), ends_at=iso(current["ends_at"]),
                resource=RESOURCE, **{k: binding[k] for k in ("issue_id", "slot_id", "run_id")})


def verify_window(read, binding, *, supervisor=None):
    return window(*read_windows(read, binding, supervisor=supervisor), binding)


def inventory(read,spec,task,**sources):
    """Inspect a real assignment before there is a registration or slot request."""
    return probe(read,dict(issue_id=spec["issue_id"],workspace_id=spec["workspace_id"],
                 project_id=spec["project_id"],run_id=task,owner_id=spec["writer"]),
                 writer_runtime=spec["writer_runtime"],**sources)


def check_index(rows, header, index):
    """Join a complete native projection to a trusted operator-only readback."""
    from hashlib import sha256
    visible=sorted(f'{uuid(c["id"])}:{c["parent_id"] or ""}:{c["revision"]}:{sha256(c["content"].encode()).hexdigest()}'
                   for c in rows)
    require(index and index["unsafe"] == 0 and type(header["reply_count"]) is int
            and index["total"]==header["reply_count"]+1 and index["progress"]>=0
            and index["progress"]+len(rows)==index["total"]
            and sha256(",".join(visible).encode()).hexdigest()==index["visible_sha256"],
            "unconfirmed scheduler coverage")


def snapshot(read,binding,*,supervisor=None,progress=None):
    issue = read("issue", "get", SCHEDULE)
    rows = read("issue", "comment", "list", SCHEDULE, "--thread", ROOT, "--full")
    roots = read("issue", "comment", "list", SCHEDULE, "--roots-only", "--summary")
    root, = [r for r in roots if r["id"] == ROOT]
    require(root.get("issue_id") == SCHEDULE and not root.get("restricted")
            and type(root.get("reply_count")) is int and root["reply_count"] >= 0,
            "incomplete scheduler thread")
    if progress is None:
        require(root["reply_count"]+1 == len(rows),"incomplete scheduler thread")
    else:
        check_index(rows,root,progress(binding))
    index = {r["id"]:r for r in rows}
    owners = {uuid(binding["owner_id"])}
    for row in rows:
        require(row["issue_id"] == SCHEDULE and ancestry(row,index)
                and not any(row.get(k) for k in ("restricted","content_truncated","thread_folded",
                                                 "folded_count","deleted_at")), "incomplete scheduler row")
        if payload(row["content"]):
            require(row["author_type"] == "agent", "unconfirmed scheduler")
            owners.add(uuid(row["author_id"]))

    def cached(*args):
        return issue if args[1] == "get" else rows

    query = owner_history if not any(k in binding for k in ("slot_id","registration_id","window_id")) else read_windows
    return rows,{owner:query(cached,dict(binding,owner_id=owner),supervisor=supervisor)
                 for owner in sorted(owners)}


def probe(read, binding, *, supervisor=None, writer_runtime=None, progress=None):
    """Observe all owners in the original schedule. Never synthesize or reserve a window."""
    task, = [r for r in read("issue","runs",uuid(binding["issue_id"]),"--active")
             if r["id"] == uuid(binding["run_id"])]
    require(task["agent_id"] == uuid(binding["owner_id"]) and task["status"] == "running"
            and task["issue_id"] == binding["issue_id"] and task["workspace_id"] == binding["workspace_id"]
            and not task.get("restricted") and (writer_runtime is None or task.get("runtime_id")==uuid(writer_runtime)),
            "unexpected execution Run")
    trigger = task.get("trigger_comment_id")
    if trigger:
        uuid(trigger)
    _, by_owner = snapshot(read,binding,supervisor=supervisor,progress=progress)
    inspect_only = not any(k in binding for k in ("slot_id","registration_id","window_id"))
    held, originals = [], []
    for owner, (grants,endings) in by_owner.items():
        for ident, grant in grants.items():
            if ident not in endings:
                held.append(ident)
            if not inspect_only and owner == binding["owner_id"] and matches(binding,grant):
                originals.append((ident, grant, endings.get(ident)))

    result = dict(unreturned=len(held), execution_permitted=False, reservation_created=False,
                  execution_run=task["id"], scheduler_issue=SCHEDULE, scheduler_root=ROOT,
                  trigger_parent=trigger, cross_card_write_verified=False,
                  route="trigger_parent_only" if trigger else
                        "direct_unverified" if task.get("kind")=="direct" else "unknown",
                  cross_host_lock_verified=False, window_verified=False)
    if inspect_only:
        return dict(result,status="busy" if held else "no_outstanding_seen")
    require(len(originals) <= 1, "duplicate windows for the original registration and Run")
    if "window_id" in binding:
        require(held == [uuid(binding["window_id"])] and originals and
                originals[0][0] == binding["window_id"], "wrong or conflicting GPU window")
        return dict(result,status="observed",window_verified=True,
                    window=window({held[0]:originals[0][1]}, {}, binding))
    if not originals:
        return dict(result,status="busy" if held else "no_grant")
    ident, grant, ending = originals[0]
    if ending:
        return dict(result,status="returned",window_id=ident,return_id=ending[0])
    if grant.get("stopped") or grant["conflicts"] or len(held)!=1:
        return dict(result,status="reconcile",window_id=ident)
    if grant["ends_at"]-now()<JOB_TIME:
        return dict(result,status="insufficient_time",window_id=ident)
    return dict(result,status="not_started" if grant["starts_at"]>now() else "check_original",window_id=ident)


@contextmanager
def claim_lock(*, wait=True):
    # This file lock only serializes the existing POSIX scheduling host.
    require(os.name == "posix", "GPU scheduling requires the designated POSIX writer")
    import fcntl
    directory = LOCK.parent
    stat_result = directory.stat()
    require(directory.resolve() == directory and stat_result.st_uid == os.getuid()
            and stat.S_ISDIR(stat_result.st_mode) and not stat_result.st_mode & 0o077, "unsafe GPU window lock directory")
    fd = os.open(LOCK, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "ab") as handle:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
                "unsafe GPU window lock")
        fcntl.flock(fd, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def note(description, document):
    return "/note\n\n" + description + "\n\n" + MARKER + "\n" + json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def operation(kind, binding, ident=""):
    return str(uuid5(NAMESPACE_URL, "/".join(("fanren-role-first-window-v1", kind, binding["project_id"],
                                             *(binding[key] for key in COORDS), ident))))


def _sync(folder):
    fd = os.open(folder,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _legacy_paths(binding):
    require(binding["issue_id"] != FIRST_ISSUE, "managed window requires trusted native relay")
    pending = LOCK.with_suffix(".handoff")
    closed = pending.with_name(pending.name+"-"+operation("grant",binding)+".closed")
    return pending,closed


def _legacy_intent(folder, binding, kind, content=None):
    """Persist before posting. An uncertain write can only be reconciled by exact readback."""
    if not os.path.lexists(folder):
        require(content is not None, "missing handoff")
        folder.mkdir(mode=0o700)
        _sync(folder.parent)
    require(folder.resolve(strict=True)==folder and folder.is_dir()
            and folder.stat().st_uid==os.getuid() and not folder.stat().st_mode & 0o077, "unsafe handoff")
    path = folder/("legacy-"+kind+".json")
    ident = binding["window_id"] if kind=="return" else ""
    expected = dict(owner=binding["owner_id"], workspace=binding["workspace_id"],
                    operation=operation(kind,binding,ident))
    if content is not None:
        with path.open("x",encoding="utf-8") as stream:
            json.dump(dict(expected,content=content),stream)
            stream.flush()
            os.fsync(stream.fileno())
        _sync(folder)
        return expected["operation"]
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink==1,
            "different or incomplete handoff")
    raw=json.loads(path.read_text(encoding="utf-8"))
    body=raw.pop("content")
    require(raw==expected, "different pending operation")
    return body


def _legacy_grant(read,binding,supervisor,progress):
    rows,histories=snapshot(read,binding,supervisor=supervisor,progress=progress)
    grants,endings=histories[binding["owner_id"]]
    require(all(not (g.keys()-e.keys()) for owner,(g,e) in histories.items() if owner!=binding["owner_id"]),
            "another owner holds an unconfirmed window")
    return {r["id"]:r for r in rows},grants,endings


def open_window(read, post, binding, *, supervisor=None,progress=None):
    with claim_lock():
        pending,closed=_legacy_paths(binding)
        rows,grants,endings=_legacy_grant(read,binding,supervisor,progress)
        originals=[ident for ident,g in grants.items() if matches(binding,g)]
        require(len(originals)<=1, "ambiguous original GPU window")
        require(not os.path.lexists(closed),"window already returned")
        if os.path.lexists(pending):
            content=_legacy_intent(pending,binding,"grant")
            require(originals and rows[originals[0]]["content"]==content and
                    not os.path.lexists(pending/"legacy-return.json"),"reconcile original window")
        if originals:
            return window(grants,endings,dict(binding,window_id=originals[0]))
        require(not (grants.keys()-endings.keys()), "the previous GPU window has no confirmed return")
        start=now().replace(microsecond=0)
        document=dict(resource=RESOURCE,status="granted",starts_at=iso(start),ends_at=iso(start+WINDOW),
                      **{key:binding[key] for key in COORDS})
        content=note("11-05 共享排程向当前负责人 Run 签发配音单槽窗。",document)
        key=_legacy_intent(pending,binding,"grant",content)
        ident=uuid(post(SCHEDULE,ROOT,content,key))
        rows,grants,endings=_legacy_grant(read,binding,supervisor,progress)
        require(ident in rows and rows[ident]["content"]==content and rows[ident]["parent_id"]==ROOT,
                "unknown original grant")
        return window(grants,endings,dict(binding,window_id=ident))


def return_document(binding, result):
    status = result["status"]
    document = dict(resource=RESOURCE, status="returned", window_id=uuid(binding["window_id"]),
                    result=status, **{key: binding[key] for key in COORDS})
    if binding["issue_id"] == FIRST_ISSUE:
        # A historical Job still belongs to its own recording window, even if
        # this Run holds a later join-only window for the same registration.
        require(status in ("complete","unclaimed","planned") and all(
            result.get(k)==binding[k] for k in ("run_id","window_id","slot_id","registration_id")),
            "unconfirmed first-take window coordinates")
        if status == "planned":
            require(binding["slot_id"]=="T001_000_089" and result.keys()==
                    {"status","run_id","window_id","slot_id","registration_id","supervisor_sha256"},
                    "wrong planning return")
            return dict(document,generation_calls=0,supervisor_sha256=result["supervisor_sha256"])
        if status == "unclaimed":
            # Only a verified supervisor observation may describe no work.
            # A local absence, an old WAV or a join receipt is insufficient.
            require(type(result.get("generation_calls")) is int and result["generation_calls"]==0
                    and result.get("job_started") is False and result.get("pending") is False
                    and result.get("claim_consumed") is False
                    and not {"job","job_id","pid","wav_sha256","terminal_sha256"}.intersection(result),
                    "unverified no-generation window")
            document.update(generation_calls=0,job_started=False,pending=False,claim_consumed=False,
                            supervisor_sha256=result.get("supervisor_sha256"))
        else:
            document["terminal_sha256"]=result.get("terminal_sha256")
    if status == "complete":
        job = result["job"]
        require(all(type(job[key]) is int for key in ("pid", "actual_exit_code", "own_job_active_processes_after"))
                and job["pid"] > 0 and job["actual_exit_code"] == job["own_job_active_processes_after"] == 0,
                "cannot return a window without a verified Job terminal")
        require(isinstance(result["wav_sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", result["wav_sha256"]),
                "cannot return a window without the original WAV digest")
        document.update(job_pid=job["pid"], job_exit=0, job_active_after=0, wav_sha256=result["wav_sha256"])
    elif status == "before_model":
        require(result["generation_calls"] == 0 and result["job"]["actual_exit_code"] == 1
                and result["job"]["own_job_active_processes_after"] == 0 and result["window_id"] == binding["window_id"]
                and result["registration_id"] == binding["registration_id"] and result["run_id"] == binding["run_id"]
                and result["terminal_sha256"] == "6cb6b12283f9c447827ac1366c2074a9e9b3c0914ad34c0259c505450888e7e2",
                "unverified pre-model failure")
        document.update(generation_calls=0, job_pid=result["pid"], job_exit=1, job_active_after=0,
                        terminal_sha256=result["terminal_sha256"])
    else:
        require(status == "unclaimed", "cannot return a window while the original execution is uncertain")
    return document


def return_window(read, post, binding, result, *, supervisor=None,progress=None):
    document=return_document(binding,result)
    content=note("11-05 共享排程归还本次配音单槽窗。",document)
    with claim_lock():
        pending,closed=_legacy_paths(binding)
        old=os.path.lexists(closed)
        folder=closed if old else pending
        ident=binding["window_id"]
        rows,grants,endings=_legacy_grant(read,binding,supervisor,progress)
        original=grants.get(ident)
        require(original and matches(binding,original) and original["source_run"]==binding["run_id"],
                "wrong original window to return")
        if os.path.lexists(folder):
            require(_legacy_intent(folder,binding,"grant")==rows[ident]["content"],"unconfirmed legacy grant")
        elif ident in endings:
            reply,record=endings[ident]
            require(record==document,"different historical return")
            return reply
        else:
            # Imported pre-upgrade grant, already observed and bound to this Run.
            _legacy_intent(folder,binding,"grant",rows[ident]["content"])
        if os.path.lexists(folder/"legacy-return.json"):
            require(_legacy_intent(folder,binding,"return")==content,"conflicting window return")
            require(ident in endings,"reconcile original return")
            reply=endings[ident][0]
        else:
            require(not old and ident not in endings,"unexpected window return")
            key=_legacy_intent(folder,binding,"return",content)
            reply=uuid(post(SCHEDULE,ident,content,key))
            rows,_,endings=_legacy_grant(read,binding,supervisor,progress)
        require(endings.get(ident)==(reply,document) and rows[reply]["content"]==content
                and rows[reply].get("source_task_id")==binding["run_id"], "GPU window return is unconfirmed")
        if not old:
            pending.rename(closed)
            _sync(closed.parent)
        return reply
