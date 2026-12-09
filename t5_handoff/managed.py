"""Bounded T5 writer for an enrolled receipt check on the original routes."""

from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
from uuid import NAMESPACE_URL, UUID, uuid5

from .observe import digest, reconcile, require


BACKEND = "multica-backend"
MAILBOX = "mailbox"
COMPLETED = "REPORTED_COMPLETED"
ACTION = "t5-receipt-check"
VERSION = "v1"
NEXT_STEP = "仅归还本次签收回执，不做任何业务动作"
RESULT_SCOPE = "T5 原线程签收验证，非业务验收"
CLOSED_JOB = "t5-clou157-20261209-01"
CLOSED_ISSUE = "01a258df-3bbe-7223-8406-dbb64d224b66"
CLOSED_REQUEST = "t5-fanren-clou157-v1"
ROUTE_FIELDS = ("instance_id", "workspace_id", "project_id", "issue_id",
                "thread_id", "parent_id", "target_type", "target_id")


def _uuid(value):
    if not isinstance(value, str):
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _time(value):
    dt = datetime.fromisoformat(value)
    require(dt.tzinfo is not None, "timestamp_unverified")
    return dt


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _scope(identifier):
    return (
        f"仅允许云端 Dot 在凡人项目 {identifier} 的原请示直接父评论下向现任凡人项目负责人具名转达一次，"
        f"负责人仅在该投递下签收一次，动作 {ACTION}，版本 {VERSION}。禁止制作、发布、付费调用及修改其他卡。"
    )


def _reply_args(approval, target):
    handoff = str(uuid5(NAMESPACE_URL, _json(["t5", approval["project_id"], approval["request_id"]])))
    evidence = {key: approval[key] for key in ("project_id", "request_id", "issue_ref", "scope",
                                             "decision", "approver_id", "attested_by", "reply_ref")}
    signed = {"handoff_id": handoff, "action": ACTION, "version": VERSION, "next_step": NEXT_STEP}
    content = (
        "原请示已批准。本卡仅验证一次具名签收。\n"
        + _json(evidence)
        + "\n请在本评论下直接回复以下一行。\n"
        + "audit-handoff-accepted " + _json(signed)
    )
    # Backend rejects reserved native control syntax anywhere in the body.
    require(not any(ch in content.lower() for ch in ("mention:", "slash:", "audit-handoff:")),
            "reserved_delivery_content")
    return {**{key: target[key] for key in ROUTE_FIELDS}, "request_id": handoff, "content": content}


def request_claimed(args, principal, *, state_path=Path("/var/lib/multica-backend/actions.sqlite3")):
    """Read a durable exact Backend claim without opening a writable journal."""
    from multica_backend.action_journal import ActionJournal

    fields = {key: value for key, value in args.items() if key not in ("instance_id", "request_id")}
    fingerprint = ActionJournal.fingerprint(args["instance_id"], "reply_issue_thread", fields)
    with closing(sqlite3.connect(state_path.as_uri() + "?mode=ro", uri=True)) as db:
        record = ActionJournal._get(db, principal, args["request_id"], fingerprint)
    return record is not None


def read_runs(approval, *, projection):
    """Read native provenance for this exact signature through the existing read identity."""
    from decision_service.settings import ApprovalProjectSettings
    from decision_service.v2_approvals import _native_client, _native_get

    from .approval_read import _ThreadReader

    project_id = approval["project_id"]
    issue_id = approval["issue_id"]
    policy = ApprovalProjectSettings.model_validate(projection["approval_projects"][project_id])
    signature_id = approval["signature_id"]
    require(_uuid(issue_id) and _uuid(signature_id) and _uuid(approval["parent_id"])
            and approval["workspace_id"] == policy.workspace_id and approval["complete"] is True, "run_scope")

    class SignatureReader(_ThreadReader):
        source_task_id = None

        def request(self, *args, **kwargs):
            rows = super().request(*args, **kwargs)
            for row in rows:
                if row["id"] == signature_id:
                    self.source_task_id = row.get("source_task_id")
            return rows

    with _native_client(policy, projection.get("timeout_seconds", 10), field="issue_ref") as client:
        reader = SignatureReader(client, policy.workspace_id)
        comments = reader.read(policy.workspace_id, issue_id, approval["parent_id"])
        signature, = (row for row in comments if row["id"] == signature_id)
        require(any(row == signature for row in approval["comments"]) and _uuid(reader.source_task_id),
                "signature_run_unverified")
        runs, incomplete = _native_get(client, f"/api/issues/{issue_id}/task-runs",
                                       scope="issue", view="timeline")
    require(not incomplete and isinstance(runs, list), "run_history_unavailable")
    return [row for row in runs if row["id"] == reader.source_task_id]


def _recover_visible(source, approval, args):
    """Confirm a possibly committed POST using only its original native evidence."""
    if not source.claimed(args):
        return None
    handoff = args["request_id"]
    key = uuid5(NAMESPACE_URL, f"multica-audit:{args['instance_id']}:{args['workspace_id']}:{source.principal}:{handoff}")
    expected = (f"[@审计接手人](mention://agent/{args['target_id']})\n"
                f"`audit-handoff:{handoff}:{key}`\n\n{args['content']}")
    matches = [row for row in approval["comments"] if row["parent_id"] == args["parent_id"]
               and "\n`audit-handoff:" in row["content"]]
    if not matches:
        return None
    require(len(matches) == 1, "delivery_ambiguous")
    row = matches[0]
    require(row["type"] == "comment" and row["deleted_at"] is None and row["author_type"] == "member"
            and row["author_id"] == source.author and row["issue_id"] == args["issue_id"]
            and row["content"] == expected and _uuid(row["id"])
            and _time(row["created_at"]) >= _time(approval["attested_at"]), "recovered_delivery_mismatch")
    return {"author_id": row["author_id"], "handoff_id": handoff, "comment_id": row["id"]}


class Evidence:
    """Retain the exact native snapshots used by the existing observer."""

    def __init__(self, source, attempted=None):
        self.source = source
        self.project, self.approver, self.author, self.principal = (
            source.project, source.approver, source.author, source.principal)
        self.attempted = attempted

    def mail(self, *args):
        self.snapshot = self.source.mail(*args)
        return self.snapshot

    def approval(self, request_id):
        require(request_id != CLOSED_REQUEST, "closed_pilot_job")
        self.receipt = self.source.approval(request_id)
        require(self.receipt["issue_id"] != CLOSED_ISSUE and self.receipt["identifier"] != "CLOU-157",
                "closed_pilot_job")
        return self.receipt

    def delivery(self, approval):
        try:
            found = self.source.delivery(approval)
        except Exception:
            if self.attempted is None:
                raise
            found = _recover_visible(self.source, approval, self.attempted)
            require(found is not None, "delivery_unconfirmed")
        if found is None and self.attempted is not None:
            found = _recover_visible(self.source, approval, self.attempted)
        return found


def _verify_case(evidence, job_id):
    a = evidence.receipt
    case = a["identifier"]
    require(re.fullmatch(r"CLOU-[1-9][0-9]*", case) is not None and a["scope"] == _scope(case),
            "scope_not_receipt_check")
    require(a["project_id"] == evidence.project and a["instance_id"] == "tencent"
            and all(_uuid(a[key]) for key in ("workspace_id", "project_id", "issue_id", "thread_id",
                                              "parent_id", "lead_id")), "managed_target")
    p = evidence.snapshot["job"]["payload"]
    parent, = (row for row in a["comments"] if row["id"] == a["parent_id"])
    lines = parent["content"].splitlines()
    reference = f"原信箱 job_id={job_id}，原请示 request_id={p['request_id']}。"
    require(parent["type"] == "comment" and parent["deleted_at"] is None
            and parent["issue_id"] == a["issue_id"] and lines.count(a["scope"]) == 1
            and sum(line.startswith(reference) for line in lines) == 1, "managed_origin")


def _verify_mailbox_identity(call, source):
    identity = call(MAILBOX, "whoami", {})
    require(identity["service"] == "task-mailbox" and identity["subject"] == source.mailbox_subject,
            "mailbox_identity_changed")


def _confirmed_mail(call, source, job):
    _verify_mailbox_identity(call, source)
    check = call(MAILBOX, "get_job", {"job_id": job["job_id"]})
    require(check["job_id"] == job["job_id"] and check["payload_hash"] == job["payload_hash"]
            and digest(check["payload"]) == job["payload_hash"] == digest(job["payload"])
            and not check["cancel_requested"] and check["latest_result_version"] == 0
            and check["status"] == "PERSISTED", "mailbox_changed")


def _run_id(source, approval, facts):
    runs = source.runs({**approval, "signature_id": facts["signature_id"]})
    matches = [run for run in runs if run.get("trigger_comment_id") == facts["comment_id"]
               and run.get("agent_id") == approval["lead_id"]]
    require(len(matches) == 1, "run_not_proven")
    run = matches[0]
    require(run["status"] == "completed" and run.get("restricted", False) is False, "run_not_completed")
    signature, = (row for row in approval["comments"] if row["id"] == facts["signature_id"])
    require(_uuid(run["id"]) and run["issue_id"] == approval["issue_id"]
            and run["workspace_id"] == approval["workspace_id"]
            and run.get("project_id", approval["project_id"]) == approval["project_id"]
            and _time(run["started_at"]) <= _time(signature["created_at"]) <= _time(run["completed_at"]),
            "run_scope")
    return run["id"]


def _result(evidence, facts, job, expected, run_id):
    body = {"schema_version": 1, "action": ACTION, "version": VERSION, "scope": RESULT_SCOPE,
            "business_status": "completed", "request_id": facts["request_id"],
            "issue_id": evidence.receipt["issue_id"], "accepted_by": evidence.receipt["lead_id"],
            "handoff_id": facts["handoff_id"], "acceptance_comment_id": facts["signature_id"],
            "dispatch_comment_id": facts["comment_id"], "multica_run_id": run_id,
            "source_job_payload_sha256": expected}
    event_id = "t5-" + digest([job["job_id"], expected, "named-accepted", facts["handoff_id"], facts["signature_id"]])
    return {"job_id": job["job_id"], "event_id": event_id, "status": COMPLETED, "result": body}


def _check_result(saved, frozen):
    require(all(saved.get(key) == value for key, value in frozen.items())
            and saved.get("version") == 1 and saved.get("result_hash") == digest(frozen["result"]),
            "mailbox_result_conflict")


def run_one(root, source, job_id, expected, call, mode):
    """Process one host-enrolled job under the launcher's exclusive ownership lock."""
    require(mode in ("managed", "drain") and job_id != CLOSED_JOB, "closed_or_unmanaged")
    require(re.fullmatch(r"t5-[A-Za-z0-9._:-]{1,125}", job_id) is not None
            and re.fullmatch(r"[0-9a-f]{64}", expected) is not None, "managed_job_invalid")
    require(source.principal == "github:" + source.mailbox_subject, "managed_identity_changed")
    with closing(sqlite3.connect(Path(root) / "managed.db")) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS writes (
                job_id TEXT PRIMARY KEY, approval_key TEXT NOT NULL UNIQUE,
                intent TEXT NOT NULL, report TEXT
            )
        """)
        row = db.execute("SELECT intent, report FROM writes WHERE job_id=?", (job_id,)).fetchone()
        intent, frozen = (json.loads(value) if value else None for value in row or (None, None))
        evidence = Evidence(source, intent["args"] if intent else None)
        facts, stage = reconcile(evidence, job_id, expected, {})
        _verify_case(evidence, job_id)
        job = evidence.snapshot["job"]
        a = evidence.receipt
        if stage == "pending":
            require(not intent and not job["latest_result_version"], "approval_changed")
            return {"stage": stage, **facts}
        args = _reply_args(a, job["payload"]["target"])
        current = {"args": args, "payload_hash": expected, "principal": source.principal,
                   "member": source.author, "attested_at": a["attested_at"]}
        if intent is not None:
            require(intent == current and facts.get("handoff_id", args["request_id"]) == args["request_id"],
                    "managed_intent_changed")

        if stage == "matched":
            if intent is not None:
                require(frozen is not None, "unowned_report")
                _check_result(evidence.snapshot["results"][0], frozen)
                _verify_mailbox_identity(call, source)
                _check_result(call(MAILBOX, "get_result", {"job_id": job_id, "version": 1}), frozen)
            return {"stage": stage, **facts}
        require(job["latest_result_version"] == 0, "unowned_report")

        if stage == "approved":
            if intent is not None:
                return {"stage": "delivery_unconfirmed", **facts}
            if mode == "drain":
                return {"stage": "stopped", **facts}
            require(not any(row["parent_id"] == args["parent_id"]
                            and ("audit-handoff:" in row["content"]
                                 or f"mention://agent/{args['target_id']}" in row["content"])
                            for row in a["comments"]), "possible_prior_delivery")
            _confirmed_mail(call, source, job)
            with db:
                db.execute("INSERT INTO writes(job_id, approval_key, intent) VALUES (?, ?, ?)",
                           (job_id, _json([a["project_id"], a["request_id"]]), _json(current)))
            # The intent is durable before the only native POST can be attempted.
            response = call(BACKEND, "reply_issue_thread", args)
            if response.get("status") != "confirmed":
                return {"stage": "delivery_unconfirmed", **facts}
            receipt = response["receipt"]
            require(all(response[key] == args[key] for key in (*ROUTE_FIELDS[:4], "request_id"))
                    and all(receipt[key] == args[key] for key in ROUTE_FIELDS[4:])
                    and receipt["author_type"] == "member" and receipt["author_id"] == source.author
                    and _uuid(receipt["comment_id"]), "delivery_receipt_mismatch")
            return {"stage": "delivered", **facts, "handoff_id": args["request_id"],
                    "comment_id": receipt["comment_id"]}

        require(intent is not None, "legacy_delivery_owner_required")
        if stage == "delivered":
            return {"stage": stage, **facts}
        require(stage == "signed", "managed_stage_invalid")
        # Reconcile from native Run provenance, then see whether another report arrived.
        report = _result(evidence, facts, job, expected, _run_id(source, a, facts))
        require(frozen is None or frozen == report, "managed_result_changed")
        _confirmed_mail(call, source, job)
        if frozen is None:
            with db:
                db.execute("UPDATE writes SET report=? WHERE job_id=?", (_json(report), job_id))
        call(MAILBOX, "publish_result", report)
        saved = call(MAILBOX, "get_result", {"job_id": job_id, "version": 1})
        _check_result(saved, report)
        final = call(MAILBOX, "get_job", {"job_id": job_id})
        require(final["job_id"] == job_id and final["payload_hash"] == expected
                and final["latest_result_version"] == 1 and final["status"] == COMPLETED, "mailbox_result_advanced")
        return {**facts, "stage": "matched", "version": 1, "event_id": saved["event_id"],
                "result_hash": saved["result_hash"]}
