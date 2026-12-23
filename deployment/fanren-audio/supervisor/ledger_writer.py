"""Service side only. No IPC endpoint, environment selector or credential.

The installed scheduler must authenticate the caller, service SID and ACL,
hold the original 120 lock through readback, and derive the snapshot from
the release, current native window, Guard and independent Job evidence.
No such connection is installed by this module.
"""
from contextlib import closing
from datetime import datetime, timezone
import sqlite3
from uuid import uuid5, NAMESPACE_URL

import first_bridge
import first_cast
import first_pair
import first_quota as quota
import first_supervision as supervision
import first_workspace as ws
import managed_voice
from first_episode import canonical, digest, load, require

PIN = "54d1aa72762e95cf919b86e1c4cac3f97349e976f5b5d789bd34fd8036de140d"


def _run(request, mode):
    history = mode == "history"
    identity = request if history or mode == "preview" else request["identity"]
    if not history:
        supervision._key(identity)
    lock = getattr(first_bridge.SCHEDULER, "service_ledger_lock", None)
    require(callable(lock), "no trusted service ledger provider")
    with lock(dict(identity), mode) as proof:
        require(proof["service_acl"] is True and proof["exclusive"] is True
                and proof["identity"] == identity, "wrong service or lock")
        folder = ws.ROOT / "clou179-1201"
        path, pending = folder/"first-quota.sqlite3", folder/"first-claim.pending.json"
        for directory in (ws.ROOT, folder):
            ws._stat(directory, True)
        note = folder/"workspace.json"
        ws._stat(note)
        raw = note.read_bytes()
        require(digest(raw) == PIN, "untrusted workspace")
        doc = load(raw)
        scope, limits = doc["scope"], doc["limits"]
        b, retry = proof["binding"], proof["retry"]
        action = quota.REWORK if retry else quota.PRODUCE
        require(identity["issue_id"] == scope["issue_id"] == supervision.FIRST_ISSUE
                and all(b[k] == scope[k] for k in ("workspace_id","project_id","issue_id","episode"))
                and b["freeze_sha256"] == scope["freeze"]["sha256"]
                and identity["slot_id"] == b["slot_id"]
                and identity["registration_id"] == b["registration_id"] == first_cast.registration_id(
                    b["issue_id"], b["freeze_sha256"], b["slot_id"], retry)
                and proof["receipt_id"] == doc["receipt_id"], "wrong ledger binding")
        ws._ledger(path, scope, doc, history=True)
        require(digest(path.read_bytes()) == proof["reconciled_sha256"], "unreconciled ledger")
        prior=proof.get("transfer")
        execution=proof["coordinates"]
        if prior is not None:
            import t001_carry as old
            require(prior==old.LINK and old.target(identity) and mode in ("read","complete")
                    and proof["reconciled_sha256"]==old.LEDGER,"invalid debit transfer")
            execution=old.PREVIOUS
        intent = dict(binding=b, execution=execution, subject=first_pair.claim_only(b))
        # Enumeration errors must not hide stop markers or pending writes.
        names = {entry.name.casefold() for entry in folder.iterdir()}
        exists = pending.name in names
        if exists:
            ws._stat(pending)
            require(load(pending.read_bytes()) == intent, "other pending operation")
        if history:
            require(request == dict(issue_id=b["issue_id"], slot_id=b["slot_id"],
                                    registration_id=b["registration_id"], action=action), "wrong history key")
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                rows = db.execute("SELECT registration, action FROM debits WHERE slot=? ORDER BY rowid",
                                  (b["slot_id"],)).fetchall()
            debited = (b["registration_id"],action) in rows
            if debited:
                quota.confirm(folder,b,action)
            expected = [(first_cast.registration_id(b["issue_id"], b["freeze_sha256"], b["slot_id"], i),
                         quota.REWORK if i else quota.PRODUCE) for i in range(retry+1)]
            return dict(key=request,binding_sha256=digest(canonical(b)),pending=intent if exists else None,
                        debited=debited,latest=not exists and rows==expected)

        coords = proof["coordinates"]
        require(identity["owner_id"] == scope["writer"] and
                all(identity[k]==coords[k] for k in ("run_id","window_id")), "different run")
        if mode != "read":
            require("stop-new" not in names and "stop-new" not in
                    {entry.name.casefold() for entry in ws.ROOT.iterdir()} and proof["active_window"] is True
                    and datetime.now(timezone.utc)<datetime.fromisoformat(doc["valid_until"]), "stopped")
        args = (folder,b,action,managed_voice.WALL_SECONDS,limits)
        if mode == "preview":
            require(not exists, "pending claim")
            return dict(identity=identity,pending=False,projected=quota.preview(*args,existing=True))
        op = str(uuid5(NAMESPACE_URL,"guard.operation/v1/"+digest(canonical(
            [b["project_id"],"recording.claim",intent["subject"]]))))
        require(request == dict(identity=identity,execution=op,intent_sha256=digest(canonical(intent)),
                action=action,generation_sha256=digest(canonical(proof["generation"])))
                and proof["claim_execution"]==op, "different Guard operation")
        phase = proof["phase"] if mode=="read" else mode
        require(phase in ("preparing","debited","complete"), "unknown phase")
        if mode in ("preparing","debited"):
            require(proof["generation_eligible"] is True and proof["capacity_checked"] is True,
                    "missing live generation or balance")
        if phase=="preparing":
            if mode!="read":
                require(not exists and proof["claim_eligible"] is True, "unavailable claim")
                quota.preview(*args,existing=True)
                managed_voice.write_new(pending,intent)
            ws._stat(pending)
            require(load(pending.read_bytes())==intent,"pending mismatch")
        else:
            require(proof["claim_used"] is True and (exists or mode=="read" and phase=="complete"),
                    "missing debit evidence")
            if mode=="debited":
                quota.reserve(*args,existing=True)
            quota.confirm(folder,b,action)
            if phase=="complete":
                require(proof["terminal_identity"]==identity and proof["job_complete"] is True
                        and proof["generation_used"] is True and proof["settled"] is True,
                        "unconfirmed terminal Job")
                if mode=="complete":
                    pending.unlink()
                require(pending.name not in {entry.name.casefold() for entry in folder.iterdir()},
                        "pending not cleared")
        return dict(key=request,phase=phase)


def ledger_history(key):
    return _run(key,"history")


def ledger_preview(identity):
    return _run(identity,"preview")


def ledger_transition(key,phase):
    require(phase in ("preparing","debited","complete"), "unknown transition")
    return _run(key,phase)


def ledger_readback(key):
    return _run(key,"read")
