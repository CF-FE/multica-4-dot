"""Disabled supervisor candidate. No production connection, launch, debit or return.

Only the exclusive launch authority may use this protocol. All launch paths
must use the SAME durable supervisor store, before process creation. This
table models its state, never a second schedule or quota ledger. Only a fresh
successful reserve_start may proceed. Lost acknowledgement means reconcile.
Independent supervisor readers supply original records, never worker claims.
Guard, local accounting and window return remain separate checks.
"""
import re
import sqlite3

from first_episode import canonical, digest, load, require, uuid
from managed_voice import MUTEX, RATE
from role_window import COORDS, FIRST_ISSUE, RESOURCE

SCHEMA = """CREATE TABLE supervision (
    window_id TEXT PRIMARY KEY NOT NULL, identity BLOB NOT NULL,
    branch TEXT NOT NULL CHECK(branch IN ('start','sealed')),
    dispatched INTEGER NOT NULL DEFAULT 0 CHECK(dispatched IN (0,1)),
    proof BLOB, pin TEXT, CHECK((proof IS NULL) = (pin IS NULL)))"""


def _key(identity):
    require(identity.keys() == {*COORDS, "window_id", "resource", "owner_id"}
            and identity["issue_id"] == FIRST_ISSUE and identity["resource"] == RESOURCE
            and re.fullmatch(r"T[0-9]+_[0-9]+_[0-9]+", identity["slot_id"]), "wrong job coordinates")
    for field in ("window_id", "registration_id", "run_id", "owner_id"):
        uuid(identity[field])
    return identity["window_id"], canonical(identity)


def _choose(db, identity, branch):
    # No replace, expiry, reset or retry. The committed unique row is the fence.
    require(not db.in_transaction, "requires independent transaction")
    try:
        with db:
            db.execute("INSERT INTO supervision(window_id,identity,branch) VALUES(?,?,?)",
                       (*_key(identity), branch))
    except sqlite3.IntegrityError as exc:
        raise ValueError("window already decided; reconcile original") from exc


def reserve_start(db, identity):
    _choose(db, identity, "start")
    return dict(identity)


def start_identity(item):
    coords = dict(item.binding, **item.execution)
    identity = dict(owner_id=item.spec["writer"], resource=RESOURCE,
                    **{k:coords[k] for k in (*COORDS, "window_id")})
    _key(identity)
    return identity


def source():
    """The reviewed bridge owns the provider. Never accept a worker-selected path."""
    import first_bridge
    provider = getattr(first_bridge.SCHEDULER, "supervision", None)
    require(provider is not None and callable(getattr(provider, "reserve_start", None))
            and callable(getattr(provider, "readback", None))
            and callable(getattr(provider, "launch", None)), "no supervised launch provider")
    return provider


def attended(identity):
    return (identity["issue_id"]==FIRST_ISSUE and identity["slot_id"]=="T001_000_089"
            and identity["registration_id"]=="8de1d7bf-e68c-50f0-a4c6-b01f7c79b41f")


def claim_start(item):
    # Under the original GPU mutex, before claim prepare. No reissue on a lost reply.
    identity = start_identity(item)
    provider = source()
    if attended(identity):
        import first_bridge
        stage = getattr(first_bridge.SCHEDULER,"stage_suspended",None)
        require(callable(stage) and callable(getattr(provider,"before_claim",None)),
                "missing attended writer or supervisor")
    require(provider.reserve_start(dict(identity)) == identity, "unknown start reservation")
    check_start(item)
    if attended(identity):
        # Only the Run which received the fresh durable reservation may create.
        # A disconnect here leaves the start pending, never eligible for sealing.
        item.stage_worker(stage,dict(identity))
    return canonical(identity)


def check_start(item):
    identity = start_identity(item)
    require(source().readback(dict(identity)) == {"branch":"start","pending":True},
            "supervisor did not confirm original start")
    return canonical(identity)


def seal(db, identity):
    _choose(db, identity, "sealed")


def _record(db, identity):
    row = db.execute("SELECT branch,proof,pin FROM supervision WHERE window_id=? AND identity=?",
                     _key(identity)).fetchone()
    require(row is not None, "unconfirmed original coordinates")
    return row


def readback(db, identity):
    branch, raw, pin = _record(db, identity)
    if raw is None:
        return dict(branch=branch, pending=True)
    require(pin == digest(raw), "supervision digest mismatch")
    proof = load(raw)
    require(proof["identity"] == identity and proof["job_started"] is (branch == "start"),
            "different original terminal")
    return dict(branch=branch, pending=False, proof=proof, sha256=pin)


def _completed(identity, evidence):
    # Read projections of the original attempt and Job files inside the supervisor.
    # The trusted reader additionally supplies the independently verified WAV digest.
    ticket = evidence["attempt"]["ticket"]
    request_raw, terminal_raw = evidence["request"], evidence["run"]
    request, terminal = load(request_raw), load(terminal_raw)
    begin, returned, wave = (evidence[k] for k in ("generate-begin","generate-return","wave"))
    slot = identity["slot_id"]
    method = request["method"]
    action = f'{identity["registration_id"]}/{slot}/{method}/1'
    require(all(ticket[k] == identity[k] for k in (*COORDS,"window_id","owner_id"))
            and request["authority"] == ticket and ticket["window"]["resource"] == RESOURCE
            and ticket["window"]["id"] == identity["window_id"]
            and all(ticket["window"][k] == identity[k] for k in ("issue_id","slot_id","run_id"))
            and request["issue_id"] == identity["issue_id"]
            and terminal["run_id"] == request["run_id"] == identity["run_id"]
            and terminal["request_sha256"] == digest(request_raw)
            and method in ("generate_custom_voice", "generate_voice_clone")
            and evidence["attempt"]["job_id"] == action
            and all(r["api_action"] == action for r in (request,terminal,begin,returned,wave)),
            "wrong supervised action")
    job, mutex = terminal["job"], terminal["mutex"]
    require(mutex["name"] == MUTEX and mutex["released"] is True and mutex["closed"] is True
            and mutex["session_id"] == request["session"]
            and job["label"] == "qwen" and job["finished_utc"]
            and job["suspended_before_job_assignment"] is True
            and type(job["pid"]) is int and job["pid"] > 0 and job["samples"] > 0
            and job["stop_reason"] is None and not job["observation_failures"]
            and not {"supervisor_error","reclaim_error","reclaim_status"}.intersection(job)
            and all(type(job[k]) is int and job[k] == 0
                    for k in ("actual_exit_code","own_job_active_processes_after")), "unsettled Job")
    require(request["source_slot"]["id"] == slot and begin["phrase_slots"] == [request["source_slot"]]
            and all(type(n) is int and n == 1 for n in
                    (request["max_generation_calls"],begin["count"],returned["count"],returned["waveform_count"]))
            and returned["sample_rate"] == RATE and wave["readback"] == "exact_pcm"
            and wave["sha256"] == evidence["verified_wav_sha256"]
            and re.fullmatch("[a-f0-9]{64}", wave["sha256"]), "unverified generation")
    return dict(pid=job["pid"], exit=job["actual_exit_code"], terminal_sha256=digest(terminal_raw),
                wav_sha256=wave["sha256"], generation_calls=1)


def finish(db, identity, *, supervisor_read):
    """Collect only after a committed fence. No read failure can imply no start."""
    require(not db.in_transaction and callable(supervisor_read), "missing supervisor source")
    branch, raw, _ = _record(db, identity)
    require(raw is None, "already final; read original")
    observed = supervisor_read(dict(identity), branch)
    require(observed and observed["identity"] == identity and observed["pending"] is False
            and observed["supervisor_final"] is True and type(observed["processes_after"]) is int
            and observed["processes_after"] == 0, "missing independent terminal")
    if branch == "start":
        require(observed.get("process_created",True) is True and observed.get("job_started",True) is True,
                "conflicting launch evidence")
        details = _completed(identity, observed)
    else:
        require(observed["process_created"] is False and type(observed["generation_calls"]) is int
                and observed["generation_calls"] == 0
                and observed.keys() == {"identity","pending","supervisor_final","processes_after",
                                       "process_created","generation_calls"}, "conflicting no-start evidence")
        details = dict(generation_calls=0, process_created=False)
    raw = canonical(dict(identity=identity, supervisor_final=True, processes_after=0,
                         job_started=branch == "start", **details))
    with db:
        updated = db.execute("UPDATE supervision SET proof=?,pin=? WHERE window_id=? AND identity=? "
                             "AND branch=? AND proof IS NULL", (raw,digest(raw),*_key(identity),branch))
        require(updated.rowcount == 1, "terminal conflict; reconcile original")
    return readback(db, identity)
