"""Claim and return one GPU0 window through the original 11-05 schedule."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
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
    if document.get("result") == "complete":
        require(document.keys() == fields | {"job_pid","job_exit","job_active_after","wav_sha256","terminal_sha256"}
                and all(type(document[k]) is int for k in ("job_pid","job_exit","job_active_after"))
                and document["job_pid"] > 0 and document["job_exit"] == document["job_active_after"] == 0
                and all(isinstance(document[k],str) and re.fullmatch("[0-9a-f]{64}",document[k])
                        for k in ("wav_sha256","terminal_sha256")), "unverified GPU terminal")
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


def verify_window(read, binding):
    return window(*read_windows(read, binding), binding)


@contextmanager
def claim_lock():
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
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield


def note(description, document):
    return "/note\n\n" + description + "\n\n" + MARKER + "\n" + json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def operation(kind, binding, ident=""):
    return str(uuid5(NAMESPACE_URL, "/".join(("fanren-role-first-window-v1", kind, binding["project_id"],
                                             *(binding[key] for key in COORDS), ident))))


def open_window(read, post, binding):
    with claim_lock():
        grants, endings = read_windows(read, binding)
        originals = [ident for ident, record in grants.items() if matches(binding, record)]
        require(len(originals) <= 1, "ambiguous original GPU window")
        if originals:
            return window(grants, endings, dict(binding, window_id=originals[0]))
        require(not (grants.keys() - endings.keys()), "the previous GPU window has no confirmed return")
        start = now().replace(microsecond=0)
        document = dict(resource=RESOURCE, status="granted", starts_at=iso(start), ends_at=iso(start+WINDOW),
                        **{key: binding[key] for key in COORDS})
        content = note("11-05 共享排程向当前负责人 Run 签发配音单槽窗。", document)
        ident = uuid(post(SCHEDULE, ROOT, content, operation("grant", binding)))
        return verify_window(read, dict(binding, window_id=ident))


def return_window(read, post, binding, result, *, supervisor=None):
    status = result["status"]
    document = dict(resource=RESOURCE, status="returned", window_id=uuid(binding["window_id"]),
                    result=status, **{key: binding[key] for key in COORDS})
    if binding["issue_id"] == FIRST_ISSUE:
        # A historical Job still belongs to its own recording window, even if
        # this Run holds a later join-only window for the same registration.
        require(status in ("complete","unclaimed") and all(
            result.get(k)==binding[k] for k in ("run_id","window_id","slot_id","registration_id")),
            "unconfirmed first-take window coordinates")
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
    content = note("11-05 共享排程归还本次配音单槽窗。", document)
    with claim_lock():
        grants, endings = read_windows(read, binding, supervisor=supervisor)
        original = grants.get(binding["window_id"])
        require(original is not None and matches(binding, original) and original["source_run"] == binding["run_id"],
                "wrong original window to return")
        if binding["issue_id"] == FIRST_ISSUE:
            _terminal(document,original,binding["run_id"],binding["owner_id"],supervisor)
        if binding["window_id"] in endings:
            ident, record = endings[binding["window_id"]]
            require(record == document, "the original window already has a different return")
            return ident
        ident = uuid(post(SCHEDULE, binding["window_id"], content, operation("return", binding, binding["window_id"])))
        _, endings = read_windows(read, binding, supervisor=supervisor)
        require(endings.get(binding["window_id"]) == (ident, document), "GPU window return is unconfirmed")
        return ident
