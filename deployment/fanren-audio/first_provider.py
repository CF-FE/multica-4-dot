"""Service-side boundary. No port, worker credentials or production enrollment.

The host owns the connection, identity lookup, current dispatch lookup and fixed
Job factory. Only request(operation, coordinates) is exposed to a client. The
worker has no handle to this object, its database, or its terminal collector.
"""
from datetime import datetime, timezone
from first_episode import require, uuid
import first_supervision as evidence


class Provider:
    def __init__(self, db, *, policy, principal, authorize, launch_fixed, observe, ledger=None, attended_job=None):
        self.db = db
        self.policy = dict(policy)
        self.principal = principal
        self.authorize = authorize
        self.launch_fixed = launch_fixed
        self.observe = observe
        self.ledger = ledger
        self.attended_job = attended_job
        require(uuid(policy["writer"]) != uuid(policy["reader"])
                and policy["issue"] == evidence.FIRST_ISSUE, "conflicting supervision roles")

    def _check(self, op, key):
        history = op == "ledger_history"
        if history:
            require(set(key)=={"issue_id","slot_id","registration_id","action"}
                    and key["issue_id"]==self.policy["issue"] and uuid(key["registration_id"])
                    and key["action"] in ("recording.produce","recording.rework"),
                    "invalid original ledger request")
        else:
            evidence._key(key)
        # The trusted channel resolves the caller afresh, including the reader's
        # own Run. It must not accept a caller ID supplied in request data.
        actor = self.principal()
        p = self.policy
        reader = op == "terminal"
        require(op in ("before_prepare","before_consume","reserve","status","launch","terminal","ledger_preview","ledger_history",
                       "ledger_readback","preparing","debited","complete")
                and all(actor[k] == uuid(p[k]) for k in ("workspace","project","issue","runtime"))
                and actor["agent"] == (p["reader"] if reader else p["writer"])
                and (history or key["owner_id"] == p["writer"]) and actor["running"] is True
                and uuid(actor["task"]) and (history or reader or actor["task"] == key["run_id"])
                and datetime.now(timezone.utc) < p["expires"], "unauthorized supervision request")
        # Check current trusted dispatch, stops and exact verb. Launch additionally
        # needs the original claim, debit and production route before creation.
        require(self.authorize(actor, op, dict(key)) is True, "missing current authority")

    def _held(self,key,stage):
        # A service-owned object bound once to the original handles. No PID,
        # handle, readiness flag or new factory may come from the requester.
        job=self.attended_job
        require(job is not None and job is self.observe, "no original attended Job")
        job.verify_suspended(key,stage)

    def request(self, op, identity):
        key = dict(identity)
        if op in ("ledger_preview","ledger_history","ledger_readback","preparing","debited","complete"):
            require(self.ledger is not None,"ledger service unavailable")
            if op in ("ledger_preview","ledger_history"):
                self._check(op,key)
                return getattr(self.ledger,op)(key)
            require(set(key)=={"identity","execution","action","generation_sha256","intent_sha256"},
                    "invalid ledger coordinates")
            self._check(op,key["identity"])
            if op=="ledger_readback":
                return self.ledger.ledger_readback(key)
            if op=="complete" and evidence.attended(key["identity"]):
                # The writer reaches complete only after releasing the mutex
                # and writing run.json. Collect server-side from held handles.
                identity=key["identity"]
                if evidence.readback(self.db,identity)["pending"]:
                    require(self.observe is self.attended_job and self.attended_job is not None,
                            "lost original attended Job")
                    self.collect(identity)
            # A completed Job can settle its own pending claim before the
            # scheduler joins terminal and accounting records for return.
            # Serialize with the launch CAS on this same supervision store.
            # A lost launch reply is still dispatched, even before proof exists.
            require(not self.db.in_transaction, "busy supervisor")
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                state=evidence.readback(self.db,key["identity"])
                dispatched,=self.db.execute(
                    "SELECT dispatched FROM supervision WHERE window_id=? AND identity=?",
                    evidence._key(key["identity"])).fetchone()
                require(state["branch"]=="start" and state["pending"] is (op!="complete")
                        and dispatched==int(op=="complete"),"wrong supervision phase")
                if op!="complete" and evidence.attended(key["identity"]):
                    self._held(key["identity"],op)
                return self.ledger.ledger_transition(key,op)
        self._check(op, key)
        if op in ("before_prepare","before_consume"):
            require(evidence.attended(key) and not self.db.in_transaction, "not an attended claim")
            stage="prepared" if op=="before_consume" else "preparing"
            with self.db:
                self.db.execute("BEGIN IMMEDIATE")
                row=self.db.execute("SELECT branch,dispatched,proof FROM supervision WHERE window_id=? AND identity=?",
                                    evidence._key(key)).fetchone()
                require(row==("start",0,None), "worker is not pending before dispatch")
                self._held(key,stage)
            return dict(identity=key,stage=stage)
        if op == "reserve":
            return evidence.reserve_start(self.db, key)
        if op == "launch":
            require(not self.db.in_transaction, "uncommitted scheduler transaction")
            if evidence.attended(key):
                self._held(key,"launch")
            with self.db:
                cursor = self.db.execute(
                    "UPDATE supervision SET dispatched=1 WHERE window_id=? AND identity=? "
                    "AND branch='start' AND dispatched=0 AND proof IS NULL", evidence._key(key))
                require(cursor.rowcount == 1, "not a fresh launch; reconcile original")
            # A crash here leaves a durable unresolved start, never a new attempt.
            self._check(op, key)
            if evidence.attended(key):
                # The writer resumes the bound process. Never create a second one.
                return self.attended_job.permit_once(dict(key))
            return self.launch_fixed(dict(key))
        result = evidence.readback(self.db, key)
        if op == "status":
            return dict(branch=result["branch"], pending=result["pending"])
        require(result["pending"] is False, "no independent terminal")
        return result

    def collect(self, key):
        """Internal service only. No client accepts evidence or selects the branch."""
        row = self.db.execute("SELECT branch,dispatched FROM supervision WHERE window_id=? AND identity=?",
                              evidence._key(key)).fetchone()
        require(row in (("sealed",0),("start",1)), "missing service launch or seal")
        return evidence.finish(self.db, key, supervisor_read=self.observe)


class Client:
    """Only the installed transport may select a service. No local command fallback."""
    def __init__(self, send):
        self._send = send

    def reserve_start(self, key):
        return self._send("reserve", key)

    def readback(self, key):
        return self._send("status", key)

    def before_claim(self,key,stage):
        require(stage in ("preparing","prepared"),"invalid claim checkpoint")
        return self._send("before_consume" if stage=="prepared" else "before_prepare",key)

    def launch(self, key):
        return self._send("launch", key)

    def terminal(self, key):
        return self._send("terminal", key)

    def ledger_preview(self,key):
        return self._send("ledger_preview",key)

    def ledger_history(self,key):
        return self._send("ledger_history",key)

    def ledger_readback(self,key):
        return self._send("ledger_readback",key)

    def ledger_transition(self,key,phase):
        require(phase in ("preparing","debited","complete"),"unknown ledger phase")
        return self._send(phase,key)


def scheduler_terminal(key, *, read_terminal, read_accounting, transfer=None):
    """Join two independently obtained records inside the trusted scheduler.

    Accounting derives the exact two operation IDs from the original dispatch,
    reconciles all pending/reserved uses and checks the transferred ledger. A
    missing operation, even on a sealed window, is not proof of a free return.
    """
    evidence._key(key)
    record = read_terminal(dict(key))
    require(record["pending"] is False and record["branch"] in ("start", "sealed"),
            "not a final supervision record")
    proof = record["proof"]
    started = record["branch"] == "start"
    require(evidence.digest(evidence.canonical(proof)) == record["sha256"]
            and proof["identity"] == key and proof["job_started"] is started
            and proof["supervisor_final"] is True and proof["processes_after"] == 0
            and type(proof["processes_after"]) is int and type(proof["generation_calls"]) is int
            and proof["generation_calls"] == int(started)
            and (started or proof["process_created"] is False), "invalid supervisor source")
    account = read_accounting(dict(key))
    require(account["identity"] == key and account["pending"] is False
            and account["tickets_pending"] is False and account["debited"] is started,
            "unreconciled accounting")
    claim, generation = account["operations"]
    require(claim["action"] == "recording.claim" and generation["action"] in
            ("recording.produce","recording.rework") and
            uuid(claim["execution"]) != uuid(generation["execution"]), "wrong operations")
    receipts = []
    if transfer is not None:
        import t001_carry as old
        require(transfer==old.LINK and old.target(key) and claim["execution"]==old.CLAIM
                and generation["action"]=="recording.produce" and generation["execution"]==old.PRODUCE
                and started,"different transfer")
    for op in (claim, generation):
        row = op["receipt"]
        task=old.RUN if transfer is not None and op is claim else key["run_id"]
        require(row["task"] == task and row["registration_id"] == key["registration_id"]
                and row["execution"] == op["execution"] and row["action"] == op["action"]
                and row["used"] is started and row["status"] == ("writer_returned" if started else "unused_verified"),
                "inconsistent original receipt")
        receipts.append({k:row[k] for k in ("task","registration_id","execution","action","used","status")})
    result = {k:proof[k] for k in ("identity","supervisor_final","processes_after","job_started","generation_calls")}
    if transfer is not None:
        result["transfer"]=transfer
    if started:
        result.update({k:proof[k] for k in ("pid","exit","terminal_sha256","wav_sha256")})
    else:
        result.update(claim_consumed=False, guard_clear=True)
    return dict(result,pending=False,source_sha256=record["sha256"],tickets_pending=False,
                guard=receipts,debit_confirmed=started)
