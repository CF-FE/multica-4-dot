"""One Dot sweep. Connections and the per-job authority come from the trusted host."""

import json
import sqlite3
from uuid import UUID, NAMESPACE_URL, uuid5

from decision_service.dot_poll import (
    PollError, PollState, acknowledgement, matching_delivery, native_evidence_ref, thread_comments,
)
from decision_service.storage import canonical, digest

from .result import ResultConflict, checked_snapshot, freeze_result, publish_progress, read_progress


THREAD = ("instance_id", "workspace_id", "project_id", "issue_id", "thread_id")
APPROVAL = ("project_id", "request_id", "issue_ref", "scope")
TARGET = ("target_type", "target_id")


def fields(record, keys):
    return {key: record[key] for key in keys}


def require(condition, reason):
    if not condition:
        raise PollError(reason)


class Ledger(PollState):
    """One state file per Dot route. Commit discovery and its cursor together."""

    def __init__(self, path, identity):
        super().__init__(path, identity["principal"])
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS t5_cursor (
                    id INTEGER PRIMARY KEY CHECK(id=1), identity TEXT NOT NULL, cursor INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS t5_jobs (
                    job_id TEXT PRIMARY KEY, payload_hash TEXT NOT NULL,
                    approval_key TEXT UNIQUE, intent TEXT, attempted INTEGER NOT NULL DEFAULT 0,
                    receipt TEXT, progress TEXT, done INTEGER NOT NULL DEFAULT 0
                );
            """)
            db.execute("INSERT OR IGNORE INTO t5_cursor VALUES (1, ?, 0)", (canonical(identity),))
            saved, self.cursor = db.execute("SELECT identity, cursor FROM t5_cursor").fetchone()
            require(saved == canonical(identity), "dot_identity_changed")

    async def discover(self, mailbox, recipient):
        while True:
            page = await mailbox("list_events", {"cursor": self.cursor, "limit": 100, "recipient": recipient})
            events = page["events"]
            require(isinstance(events, list) and type(page["has_more"]) is bool
                    and (events or not page["has_more"]), "invalid_event_page")
            cursor = self.cursor
            with self.connect() as db:
                for event in events:
                    require(type(event["cursor"]) is int and event["cursor"] > cursor, "invalid_event_cursor")
                    cursor = event["cursor"]
                    if event["event_type"] == "JOB_PERSISTED":
                        job_id, hashed = event["job_id"], event["data"]["payload_hash"]
                        db.execute("INSERT OR IGNORE INTO t5_jobs(job_id,payload_hash) VALUES (?,?)",
                                   (job_id, hashed))
                        saved = db.execute("SELECT payload_hash FROM t5_jobs WHERE job_id=?", (job_id,)).fetchone()
                        require(saved and saved[0] == hashed, "job_conflict")
                require(type(page["next_cursor"]) is int and page["next_cursor"] == cursor,
                        "invalid_event_cursor")
                db.execute("UPDATE t5_cursor SET cursor=max(cursor,?)", (cursor,))
            self.cursor = cursor
            if not page["has_more"]:
                return

    def pending(self):
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM t5_jobs WHERE done=0 ORDER BY rowid").fetchall()

    def freeze(self, job_id, intent):
        grant = intent["grant"]
        key = canonical([grant["project_id"], grant["request_id"]])
        with self.connect() as db:
            try:
                db.execute("UPDATE t5_jobs SET approval_key=?,intent=? WHERE job_id=? AND intent IS NULL",
                           (key, canonical(intent), job_id))
            except sqlite3.IntegrityError as exc:
                raise PollError("approval_already_bound") from exc
            saved = db.execute("SELECT intent FROM t5_jobs WHERE job_id=?", (job_id,)).fetchone()
            require(saved and saved[0] == canonical(intent), "intent_conflict")
            return json.loads(saved[0])

    def claim(self, job_id):
        with self.connect() as db:
            changed = db.execute("UPDATE t5_jobs SET attempted=1 WHERE job_id=? AND attempted=0", (job_id,))
            require(changed.rowcount == 1, "delivery_in_progress")

    def save_receipt(self, job_id, receipt):
        with self.connect() as db:
            db.execute("UPDATE t5_jobs SET receipt=coalesce(receipt,?) WHERE job_id=?", (canonical(receipt), job_id))
            saved = db.execute("SELECT receipt FROM t5_jobs WHERE job_id=?", (job_id,)).fetchone()
            require(saved[0] == canonical(receipt), "receipt_conflict")

    def save_progress(self, job_id, frozen):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute("SELECT progress FROM t5_jobs WHERE job_id=?", (job_id,)).fetchone()[0]
            if prior:
                prior = checked_snapshot(json.loads(prior))
            if prior and prior != frozen:
                require(prior["result"]["phase"] == "delivered"
                        and frozen["result"]["phase"] == "accepted", "progress_conflict")
            db.execute("UPDATE t5_jobs SET progress=? WHERE job_id=?", (canonical(frozen), job_id))


async def verify_approval(decision, grant):
    connection = await decision("get_approval_connection", {"project_id": grant["project_id"]})
    require(connection["connection_type"] == "confidential_oauth"
            and connection["caller_scope"] == grant["attested_by"]
            and connection["project_id"] == grant["project_id"]
            and isinstance(connection["permissions"], list)
            and "approval_attest" in connection["permissions"], "g8_connection_mismatch")
    directory = connection.get("approver_directory")
    if directory is not None:
        require(directory["status"] == "complete" and directory["workspace_id"] == grant["workspace_id"]
                and any(person["approver_id"] == grant["approver_id"] for person in directory["members"]),
                "approver_unverified")
    approval = await decision("get_approval_request", fields(grant, ("project_id", "request_id")))
    require(fields(approval, APPROVAL) == fields(grant, APPROVAL), "approval_scope_changed")
    require(approval["status"] in ("approved", "declined"), "approval_pending")
    require(approval["status"] == approval["decision"]
            and approval["attested_by"] == grant["attested_by"]
            and approval["approver_id"] == grant["approver_id"]
            and isinstance(approval["reply_ref"], str) and approval["reply_ref"].strip(), "approval_unverified")
    return approval


async def current_lead(multica, grant):
    offset = 0
    matches = []
    while True:
        page = await multica("list_projects", {**fields(grant, THREAD[:2]), "limit": 100, "offset": offset})
        require(fields(page, THREAD[:2]) == fields(grant, THREAD[:2]), "directory_scope_changed")
        matches.extend(row for row in page["projects"] if row["project_id"] == grant["project_id"])
        following = page["next_offset"]
        if following is None:
            break
        require(type(following) is int and following == offset + len(page["projects"]) and following > offset,
                "invalid_project_page")
        offset = following
    require(len(matches) == 1 and matches[0]["lead_type"] == grant["target_type"]
            and matches[0]["lead_id"] == grant["target_id"], "lead_changed")


def delivery_body(grant, approval, handoff_id):
    evidence = fields(approval, (*APPROVAL, "decision", "approver_id", "attested_by", "reply_ref"))
    if approval["decision"] == "declined":
        return "请示已拒绝，仅反馈决定，请勿执行。\n" + canonical(evidence)
    ack = {"handoff_id": handoff_id, "action": grant["action"], "version": grant["version"],
           "next_step": "请填写实际下一步"}
    return ("请示已批准，请按原范围核准执行条件。\n" + canonical(evidence)
            + "\n请直接回复本评论，首行填写\n" + "audit-handoff-accepted " + canonical(ack))


async def build_intent(job, grant, decision, principal, member_id):
    for key in (*THREAD, *TARGET, "parent_id", "request_id", "scope", "action", "version",
                "attested_by", "approver_id", "issue_ref"):
        require(isinstance(grant[key], str) and grant[key].strip(), "invalid_grant")
    require(grant["endpoint"] in ("delivered", "accepted") and grant["target_type"] in ("member", "agent")
            and native_evidence_ref(grant["issue_ref"], grant["issue_id"]) == (grant["parent_id"], None),
            "grant_scope_mismatch")
    approval = await verify_approval(decision, grant)
    handoff_id = str(uuid5(NAMESPACE_URL, canonical(["t5", grant["project_id"], grant["request_id"]])))
    known = None
    if "audit_id" in grant:
        audit = await decision("get_v2_audit", fields(grant, ("project_id", "audit_id")))
        require(audit["audit_id"] == grant["audit_id"] and audit["project_id"] == grant["project_id"]
                and audit["assigned_to"] == grant.get("audit_caller", grant["attested_by"]), "audit_changed")
        handoff_id = audit["active_handoff_id"]
        require(str(UUID(handoff_id)) == handoff_id, "invalid_handoff")
        items = [h for h in audit["handoffs"] if h["handoff_id"] == handoff_id]
        require(len(items) == 1, "audit_handoff_missing")
        known = items[0]
    body = delivery_body(grant, approval, handoff_id)
    handoff = {"handoff_id": handoff_id, "action_id": grant["action"], "action_version": grant["version"],
               "thread": {**fields(grant, THREAD[:4]), "parent_comment_id": grant["parent_id"]},
               "sender": {"kind": "member", "id": member_id},
               "target": {"kind": grant["target_type"], "id": grant["target_id"]}, "body": body}
    if known:
        # Existing wording may differ. A trusted resolver must bind that exact
        # text to this decision before it can replace the standard wording.
        if grant.get("audit_body_digest") == digest([approval, known["body"]]):
            body = handoff["body"] = known["body"]
        require(grant["thread_id"] == grant["parent_id"]
                and fields(known, handoff) == handoff, "audit_binding_conflict")
        require(known["status"] == "prepared" or known["delivery"] is not None
                or known["status"] == "delivery_unknown", "audit_not_ready")
    args = {**fields(grant, (*THREAD, "parent_id", *TARGET)), "request_id": handoff_id, "content": body}
    return {"grant": grant, "principal": principal, "report_route": job["payload"]["report_route"],
            "approval": approval, "handoff": handoff, "args": args,
            "known_id": known["delivery"]["comment_id"] if known and known["delivery"] else None,
            "audit_unknown": bool(known and known["status"] == "delivery_unknown")}


def verify_receipt(response, intent):
    args = intent["args"]
    receipt = response.get("receipt")
    require(response.get("status") == "confirmed" and response.get("action") == "reply_issue_thread"
            and fields(response, (*THREAD[:4], "request_id")) == fields(args, (*THREAD[:4], "request_id"))
            and isinstance(receipt, dict)
            and fields(receipt, ("thread_id", "parent_id", *TARGET)) == fields(args, ("thread_id", "parent_id", *TARGET))
            and receipt["author_type"] == "member" and receipt["author_id"] == intent["handoff"]["sender"]["id"]
            and str(UUID(receipt["comment_id"])) == receipt["comment_id"], "delivery_unconfirmed")
    return receipt


def original_delivery(comments, intent, known_id):
    args = intent["args"]
    marker = "audit-handoff:" + args["request_id"] + ":"
    marked = [c for c in comments if marker in (c.get("content") or "")]
    require(len(marked) == 1, "delivery_unconfirmed")
    sent = matching_delivery(comments, intent["handoff"], known_id or marked[0]["id"])
    # NativeOperations._reply_thread binds the second marker UUID to the
    # Backend principal. The audit helper alone accepts any UUID there.
    key = uuid5(NAMESPACE_URL, f"multica-audit:{args['instance_id']}:{args['workspace_id']}:"
                              f"{intent['principal']}:{args['request_id']}")
    require(sent["content"].split("\n", 2)[1] == f"`{marker}{key}`", "delivery_evidence_unconfirmed")
    return sent


async def delivery(ledger, row, intent, multica, mailbox, resolve, decision):
    args = intent["args"]
    thread = fields(args, THREAD)
    comments = await thread_comments(multica, thread)
    parents = [c for c in comments if c["id"] == args["parent_id"]]
    require(len(parents) == 1 and parents[0]["type"] == "comment" and parents[0].get("deleted_at") is None,
            "parent_unconfirmed")
    marker = "audit-handoff:" + args["request_id"] + ":"
    marked = any(marker in (c.get("content") or "") for c in comments)
    receipt = json.loads(row["receipt"]) if row["receipt"] else None
    known_id = receipt["comment_id"] if receipt else intent["known_id"]
    if marked or known_id or row["attempted"] or intent["audit_unknown"]:
        sent = original_delivery(comments, intent, known_id)
        if receipt or intent["known_id"]:
            if receipt:
                require(sent["revision"] == receipt["comment_revision"], "delivery_revision_changed")
            return sent, comments
        # Only reconcile a lost response after the original marked comment is visible.
        # A missing/deleted comment must never lead to another native write.
        require(row["attempted"] or intent["audit_unknown"], "unexpected_prior_delivery")
    else:
        grant = intent["grant"]
        await current_lead(multica, grant)
        # Directory and thread reads can span a cancellation, a revoked grant
        # or a replacement audit. Recheck the original bindings before claim.
        latest = await mailbox("get_job", {"job_id": row["job_id"]})
        require(latest["job_id"] == row["job_id"] and latest["cancel_requested"] is False
                and latest["payload_hash"] == row["payload_hash"] == digest(latest["payload"]),
                "job_changed_before_delivery")
        require(canonical(await resolve(latest)) == canonical(grant), "grant_changed_before_delivery")
        if "audit_id" in grant:
            current = await decision("get_v2_audit", fields(grant, ("project_id", "audit_id")))
            require(current["active_handoff_id"] == args["request_id"]
                    and current["assigned_to"] == grant.get("audit_caller", grant["attested_by"])
                    and current["project_id"] == grant["project_id"] and current["audit_id"] == grant["audit_id"],
                    "audit_changed_before_delivery")
        ledger.bind_native_send(args["project_id"], args["request_id"], args)
        ledger.claim(row["job_id"])
    response = await multica("reply_issue_thread", dict(args))
    receipt = verify_receipt(response, intent)
    ledger.save_receipt(row["job_id"], receipt)
    comments = await thread_comments(multica, thread)
    sent = original_delivery(comments, intent, receipt["comment_id"])
    require(sent["revision"] == receipt["comment_revision"], "delivery_revision_changed")
    return sent, comments


def milestone(intent, sent, comments):
    grant, approval = intent["grant"], intent["approval"]
    decision = approval["decision"]
    phase = "declined" if decision == "declined" else "delivered"
    result = {"approval_ref": approval["request_id"], "decision": decision,
              "handoff_id": intent["args"]["request_id"], "comment_id": sent["id"],
              "comment_url": approval["issue_ref"].partition("#")[0] + "#comment-" + sent["id"],
              **fields(grant, TARGET), "next_owner": grant["target_id"]}
    if phase == "delivered" and grant["endpoint"] == "accepted":
        ack = acknowledgement(comments, intent["handoff"], sent["id"])
        if ack and ack[1] != "请填写实际下一步":
            phase = "accepted"
            result.update(accepted_comment_id=ack[0]["id"], accepted_revision=ack[0]["revision"], next_step=ack[1])
    complete = phase != "delivered" or grant["endpoint"] == "delivered"
    return freeze_result(job_id=grant["job_id"], payload_hash=grant["payload_hash"],
                         status="REPORTED_COMPLETED" if complete else "UNKNOWN", result={**result, "phase": phase})


async def follow(ledger, row, recipient, member_id, mailbox, decision, multica, resolve, stop_new):
    job_id = row["job_id"]
    job = await mailbox("get_job", {"job_id": job_id})
    require(job["job_id"] == job_id and job["payload"]["recipient"] == recipient
            and job["payload_hash"] == row["payload_hash"] == digest(job["payload"]), "job_conflict")
    prior = json.loads(row["progress"]) if row["progress"] else None
    if prior:
        try:
            await read_progress(mailbox, prior)
        except ResultConflict:
            # A higher phase must be proven on the original thread first.
            if prior["result"]["phase"] != "delivered":
                raise
    intent = json.loads(row["intent"]) if row["intent"] else None
    if intent:
        require(intent["principal"] == ledger.caller_scope and intent["report_route"] == job["payload"]["report_route"]
                and intent["grant"]["payload_hash"] == row["payload_hash"]
                and intent["grant"]["job_id"] == job_id and intent["handoff"]["sender"]["id"] == member_id,
                "intent_conflict")
    if not row["attempted"] and not (intent and (intent["known_id"] or intent["audit_unknown"])):
        require(not stop_new and job["cancel_requested"] is False, "new_delivery_stopped")
        grant = await resolve(job)
        require(grant and grant["active"] is True and grant["job_id"] == job_id
                and grant["payload_hash"] == row["payload_hash"], "grant_unavailable")
        candidate = await build_intent(job, grant, decision, ledger.caller_scope, member_id)
        intent = ledger.freeze(job_id, candidate)
    sent, comments = await delivery(ledger, row, intent, multica, mailbox, resolve, decision)
    frozen = milestone(intent, sent, comments)
    if frozen["result"]["phase"] == "accepted" and not (prior and prior["result"]["phase"] == "accepted"):
        # A former lead may still reply under the original comment after reassignment.
        await current_lead(multica, intent["grant"])
    ledger.save_progress(job_id, frozen)
    verified = await publish_progress(mailbox, frozen)
    if verified["status"] == "REPORTED_COMPLETED":
        with ledger.connect() as db:
            db.execute("UPDATE t5_jobs SET done=1 WHERE job_id=?", (job_id,))
    return {"job_id": job_id, **verified["result"], **fields(verified, ("event_id", "version", "result_hash"))}


async def scan_once(state, *, recipient, principal, member_id, mailbox, decision, multica, resolve, stop_new=False, enrolled=None):
    """Consume new events first, then revisit every unfinished original job."""
    identity = await mailbox("whoami", {})
    require(identity["service"] == "task-mailbox" and all(isinstance(value, str) and value.strip()
            for value in (identity["subject"], principal, member_id, recipient)),
            "dot_identity_unavailable")
    ledger = Ledger(state, {"recipient": recipient, "principal": principal, "member_id": member_id,
                            "subject": identity["subject"]})
    scan_error = None
    try:
        await ledger.discover(mailbox, recipient)
    except (PollError, OSError, KeyError, ValueError, TypeError) as error:
        scan_error = error.code if isinstance(error, PollError) else "incomplete_event_scan"
    jobs = []
    for row in ledger.pending():
        # The Dot inbox also contains ordinary work. Keep its cursor reference
        # for later enrollment, without opening unrelated jobs or losing obligations.
        if enrolled is not None and row["job_id"] not in enrolled and not row["intent"]:
            continue
        try:
            jobs.append(await follow(ledger, row, recipient, member_id, mailbox, decision, multica, resolve, stop_new))
        except (PollError, OSError, KeyError, ValueError, TypeError, AttributeError, sqlite3.Error) as error:
            reason = error.code if isinstance(error, PollError) else type(error).__name__
            jobs.append({"job_id": row["job_id"], "phase": "pending", "reason": reason, "next_owner": recipient})
    return {"cursor": ledger.cursor, "scan_error": scan_error, "jobs": jobs}
