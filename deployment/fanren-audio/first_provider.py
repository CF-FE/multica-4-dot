"""Service-side boundary. No port, worker credentials or production enrollment.

The host owns the connection, identity lookup, current dispatch lookup and fixed
Job factory. Only request(operation, coordinates) is exposed to a client. The
worker has no handle to this object, its database, or its terminal collector.
"""
from datetime import datetime, timezone
from first_episode import require, uuid
import first_supervision as evidence


class Provider:
    def __init__(self, db, *, policy, principal, authorize, launch_fixed, observe):
        self.db = db
        self.policy = dict(policy)
        self.principal = principal
        self.authorize = authorize
        self.launch_fixed = launch_fixed
        self.observe = observe
        require(uuid(policy["writer"]) != uuid(policy["reader"])
                and policy["issue"] == evidence.FIRST_ISSUE, "conflicting supervision roles")

    def _check(self, op, key):
        evidence._key(key)
        # The trusted channel resolves the caller afresh, including the reader's
        # own Run. It must not accept a caller ID supplied in request data.
        actor = self.principal()
        p = self.policy
        reader = op == "terminal"
        require(op in ("reserve", "status", "launch", "terminal")
                and all(actor[k] == uuid(p[k]) for k in ("workspace","project","issue","runtime"))
                and actor["agent"] == (p["reader"] if reader else p["writer"])
                and key["owner_id"] == p["writer"] and actor["running"] is True
                and uuid(actor["task"]) and (reader or actor["task"] == key["run_id"])
                and datetime.now(timezone.utc) < p["expires"], "unauthorized supervision request")
        # Check current trusted dispatch, stops and exact verb. Launch additionally
        # needs the original claim, debit and production route before creation.
        require(self.authorize(actor, op, dict(key)) is True, "missing current authority")

    def request(self, op, identity):
        key = dict(identity)
        self._check(op, key)
        if op == "reserve":
            return evidence.reserve_start(self.db, key)
        if op == "launch":
            require(not self.db.in_transaction, "uncommitted scheduler transaction")
            with self.db:
                cursor = self.db.execute(
                    "UPDATE supervision SET dispatched=1 WHERE window_id=? AND identity=? "
                    "AND branch='start' AND dispatched=0 AND proof IS NULL", evidence._key(key))
                require(cursor.rowcount == 1, "not a fresh launch; reconcile original")
            # A crash here leaves a durable unresolved start, never a new attempt.
            self._check(op, key)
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

    def launch(self, key):
        return self._send("launch", key)

    def terminal(self, key):
        return self._send("terminal", key)


def scheduler_terminal(key, *, read_terminal, read_accounting):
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
    for op in (claim, generation):
        row = op["receipt"]
        require(row["task"] == key["run_id"] and row["registration_id"] == key["registration_id"]
                and row["execution"] == op["execution"] and row["action"] == op["action"]
                and row["used"] is started and row["status"] == ("writer_returned" if started else "unused_verified"),
                "inconsistent original receipt")
        receipts.append({k:row[k] for k in ("task","registration_id","execution","action","used","status")})
    result = {k:proof[k] for k in ("identity","supervisor_final","processes_after","job_started","generation_calls")}
    if started:
        result.update({k:proof[k] for k in ("pid","exit","terminal_sha256","wav_sha256")})
    else:
        result.update(claim_consumed=False, guard_clear=True)
    return dict(result,pending=False,source_sha256=record["sha256"],tickets_pending=False,
                guard=receipts,debit_confirmed=started)
