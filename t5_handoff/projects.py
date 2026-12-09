"""Resolve a project enrollment against an independent request, directory and original thread."""
from contextlib import closing
from datetime import datetime
import hashlib
import json
import re
import sqlite3
from uuid import NAMESPACE_URL, uuid5

from .managed import (_check_result, _json, _run_id, _uuid, COMPLETED, ROUTE_FIELDS,
                      CLOSED_ISSUE, CLOSED_JOB, CLOSED_REQUEST)
from .observe import digest, require
from .routing import change, handshake, read_binding


def standard_origin(job, policy, approval, parent):
    """Only new registrations, original parents and inbox submissions cross the cutover."""
    from .intake import read_standard_marker

    rule = policy["standard"]
    p = job["payload"]
    require(type(rule["after_cursor"]) is int and rule["after_cursor"] >= 0
            and policy["submission_cursor"] > rule["after_cursor"], "outside_cutover")
    boundary = datetime.fromisoformat(rule["after_utc"])
    require(boundary.tzinfo is not None and all(datetime.fromisoformat(value) > boundary
            for value in (job["created_at"], approval["opened_at"], parent["created_at"])),
            "outside_cutover")
    marker = read_standard_marker(parent["content"], approval["project_id"])
    require(all(p[k] == marker[k] for k in ("request_id", "action", "version", "scope", "endpoint"))
            and p["sender"] == approval["opened_by"]
            and p["content"] == p["scope"]
            and job["job_id"] == "t5-" + digest([approval["project_id"], p["request_id"]]),
            "nonstandard_request")


def envelope(job_id, request_id, action, version, scope, endpoint="accepted"):
    """The original project registrar supplies this same line on the parent and approval."""
    require(re.fullmatch(r"t5-[A-Za-z0-9._:-]{1,125}", job_id) is not None, "job_id")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}",request_id) is not None, "request_id")
    require(all(isinstance(x, str) and x.strip() == x and x and x.isprintable() and len(x) <= 128
                for x in (job_id, request_id, action, version)), "invalid_request")
    require(endpoint in ("delivered", "accepted", "result") and isinstance(scope, str) and scope.strip(),
            "missing_scope")
    return _json(dict(job_id=job_id, request_id=request_id, action=action, version=version,
                      endpoint=endpoint, scope=scope))


def resolve(source, job, policy):
    p = job["payload"]
    target = p["target"]
    require(job["job_id"] != CLOSED_JOB and p["request_id"] != CLOSED_REQUEST
            and target["issue_id"] != CLOSED_ISSUE and not job["cancel_requested"], "excluded_or_cancelled")
    require(p["recipient"] == policy["recipient"] == "cloud-dot" and p["schema_version"] == 1
            and p["report_route"] == "task-mailbox:original-job"
            and p["origin_task_id"] == target["issue_id"] and target["project_id"] == source.project
            and policy["workspace_id"] == target["workspace_id"] == source.workspace
            and policy["instance_id"] == target["instance_id"] == "tencent", "project_scope")
    action = p["action"]
    rule = policy["actions"][action]
    endpoint = rule.get("endpoint", "accepted")
    require(p.get("endpoint", "accepted") == endpoint, "endpoint_changed")
    a = source.approval(p["request_id"])
    require(a["complete"] is True and a["request_id"] == p["request_id"] and a["issue_ref"] == p["issue_ref"]
            and all(a[k] == target[k] for k in ROUTE_FIELDS[:6])
            and all(_uuid(target[k]) for k in ROUTE_FIELDS[1:6])
            and (a["lead_type"], a["lead_id"]) == ("agent", target["target_id"])
            and target["target_type"] == "agent" and _uuid(a["lead_id"]), "directory_changed")
    author = a["opened_by"]
    require(author == "multica-agent-" + a["lead_id"] or author in policy.get("registrars", []),
            "untrusted_registrar")
    parent, = [c for c in a["comments"] if c["id"] == a["parent_id"]]
    if "standard" in policy:
        standard_origin(job, policy, a, parent)
    require(parent["issue_id"] == a["issue_id"] and not parent["deleted_at"] and parent["type"] == "comment"
            and ((parent["author_type"] == "agent" and "multica-agent-" + parent["author_id"] == author)
                 or (parent["author_type"] == "member" and parent["author_id"] in policy["approvers"])),
            "untrusted_origin")
    approved = envelope(job["job_id"], p["request_id"], action, p["version"], p["scope"], endpoint)
    require(a["scope"] == approved and parent["content"].splitlines().count(approved) == 1, "scope_changed")
    if a["status"] != "pending":
        require(a["status"] == a["decision"] and a["decision"] in ("approved", "declined")
                and a["attested_by"] == policy["witness"] and a["approver_id"] in policy["approvers"]
                and a["attested_at"] and a["reply_ref"], "decision_unverified")
        if "standard" in policy:
            require(datetime.fromisoformat(a["attested_at"]) >= datetime.fromisoformat(a["opened_at"]),
                    "stale_decision")
    a["gateway_principal"] = source.principal
    return a


def _quiet_receipt(route):
    from .intake import STANDARD_ACTION
    return route["action"] == STANDARD_ACTION and route.get("endpoint", "accepted") == "accepted"


def plan(job, a, existing):
    p = job["payload"]
    h = str(uuid5(NAMESPACE_URL, _json(["t5", a["project_id"], a["request_id"]])))
    evidence = {k: a[k] for k in ("project_id", "request_id", "scope", "issue_ref", "decision",
                                   "approver_id", "attested_by", "reply_ref")}
    content = _json(evidence)
    if a["decision"] == "declined":
        content += "\n请示已拒绝，只反馈决定，不执行。"
    elif p.get("endpoint", "accepted") != "delivered":
        if _quiet_receipt(p):
            content += ("\n本次只核对决定并具名签收。后续业务另沿原项目权限和入口办理，不在本次执行。"
                        "\n直接回复本评论一次，只发下方一行，保留开头的 /note 和空格，替换实际下一步。"
                        "静默签收不派工。后续按原流程办理时，仅在已授权、确需换手且无在途时另用普通回复点名接续人。\n/note ")
        else:
            content += "\n请直接回复本评论，首行填写实际下一步。\n"
        content += "audit-handoff-accepted " + _json(dict(
            handoff_id=h, action=p["action"], version=p["version"], next_step="请填写实际下一步"))
    target = {key: p["target"][key] for key in ROUTE_FIELDS}
    if existing:
        h, content = existing["handoff_id"], existing["content"]
        target["thread_id"] = existing["thread_id"]
    require(_uuid(h) and not any(x in content.lower() for x in ("mention:", "slash:", "audit-handoff:")),
            "unsafe_content")
    args = dict(target, content=content, request_id=h)
    inner = {k: v for k, v in args.items() if k not in ("request_id", "instance_id")}
    encoded = json.dumps([target["instance_id"], "reply_issue_thread", inner], sort_keys=True, separators=(",", ":"))
    binding = dict(target, schema_version=2, job_id=job["job_id"], payload_hash=job["payload_hash"],
                   approval_id=a["request_id"], request_id=h, fingerprint=hashlib.sha256(encoded.encode()).hexdigest(),
                   action=p["action"], version=p["version"], endpoint=p.get("endpoint", "accepted"),
                   event_id="t5-" + digest([job["job_id"], job["payload_hash"], h, "receipt"]),
                   generation=1, mode="prepared")
    return args, binding


def acceptance(content):
    prefix = "audit-handoff-accepted "
    lines = content.splitlines()
    require(content.count("audit-handoff-accepted") == 1, "ambiguous_receipt")
    if content.startswith("/note "):
        require(len(lines) == 1, "unexpected_receipt_format")
        lines[0] = lines[0].removeprefix("/note ")
    markers = [part for part in lines if part.startswith(prefix)]
    require(len(markers) == 1, "unexpected_receipt_format")
    line = markers[0]

    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), "duplicate_receipt_fields")
        return dict(pairs)

    ack = json.loads(line[len(prefix):], object_pairs_hook=unique)
    require(isinstance(ack, dict) and set(ack) == {"action", "version", "handoff_id", "next_step"}
            and isinstance(ack["next_step"], str) and ack["next_step"].strip(), "invalid_receipt")
    if lines[0] != line:
        require(len(lines) == 2 and lines[1] == line, "unexpected_receipt_format")
        intro = re.fullmatch(r"(?:我|本人)?已签收(?:本次|本单)?(?:受控转达|受控投递|转达|投递|请示| T5 投递)?"
                             r"(?:[。，, ]+下一步[：:]?(.+))?[。！]?", lines[0])
        require(intro and (not intro[1] or intro[1].strip().rstrip("。") ==
                           ack["next_step"].strip().rstrip("。")), "ambiguous_acceptance")
    return ack


def signed(a, delivery, binding, source, rule):
    result = dict(dispatch_comment_id=delivery["comment_id"], decision=a["decision"])
    if a["decision"] == "declined" or binding["endpoint"] == "delivered":
        return result
    replies = [c for c in a["comments"] if c["parent_id"] == delivery["comment_id"]
               and c["author_type"] == "agent" and c["author_id"] == a["lead_id"]
               and c["type"] == "comment" and not c.get("deleted_at")
               and "audit-handoff-accepted" in c["content"]]
    if not replies:
        return None
    signature, = replies
    require(not signature["content"].startswith("/note ") or _quiet_receipt(binding),
            "unexpected_receipt_format")
    ack = acceptance(signature["content"])
    require(ack["handoff_id"] == binding["request_id"] and ack["action"] == binding["action"]
            and ack["version"] == binding["version"] and isinstance(ack["next_step"], str)
            and ack["next_step"].strip() not in ("", "请填写实际下一步"), "signature_mismatch")
    facts = dict(signature_id=signature["id"], comment_id=delivery["comment_id"])
    result.update(acceptance_comment_id=signature["id"], accepted_by=a["lead_id"],
                  multica_run_id=_run_id(source, a, facts))
    if binding["endpoint"] == "result":
        # Acceptance is a separate native receipt from the designated reviewer.
        reviews = [c for c in a["comments"] if c["parent_id"] == signature["id"]
                   and c["type"] == "comment" and not c.get("deleted_at")
                   and c["author_type"] == rule["reviewer_type"] and c["author_id"] == rule["reviewer_id"]
                   and c["content"].startswith("audit-handoff-result ")]
        if not reviews:
            return None
        review, = reviews
        fact = json.loads(review["content"].splitlines()[0].split(" ", 1)[1])
        require(fact.get("handoff_id") == binding["request_id"] and fact.get("accepted") is True
                and fact.get("version") == binding["version"] and fact.get("action") == binding["action"]
                and _uuid(fact.get("result_comment_id")) and any(
                    c["id"] == fact["result_comment_id"] and c["parent_id"] == signature["id"]
                    and c["author_type"] == "agent" and c["author_id"] == a["lead_id"]
                    and c["type"] == "comment" and not c.get("deleted_at") and c["content"].strip()
                    for c in a["comments"]), "result_unverified")
        result.update(result_comment_id=fact["result_comment_id"], reviewer_id=review["author_id"],
                      review_comment_id=review["id"])
    return result


def handle(root, directory, source, snapshot, policy, connect):
    job, results = snapshot["job"], snapshot["results"]
    key, p = job["job_id"], job["payload"]
    project = source.project
    facts = dict(project_id=project, request_id=p["request_id"], version=job["latest_result_version"])
    a = resolve(source, job, policy)
    mode = policy["mode"]
    if "pilot_jobs" in policy and mode != "observe":
        require(policy["pilot_jobs"].get(key) == job["payload_hash"], "outside_pilot")
    require(mode in ("observe", "managed", "drain"), "unknown_mode")
    previous = read_binding(directory, key)
    require(not previous or previous["project_id"] == project, "wrong_project")
    if a["status"] == "pending":
        require(not previous and not results, "decision_missing")
        return dict(facts, stage="pending")
    delivery = source.delivery(a)
    if delivery:
        require(delivery["author_id"] == source.author, "sender_changed")
        facts.update(comment_id=delivery["comment_id"], handoff_id=delivery["handoff_id"])
    if not delivery:
        if "standard" in policy:
            require(a["issue_status"] not in ("done", "cancelled") and a["issue_status"],
                    "inactive_issue")
        require(not any(c["parent_id"] == a["parent_id"] and ("audit-handoff:" in c["content"]
                    or "mention://" in c["content"]) for c in a["comments"]), "prior_delivery_unclear")
    args, binding = plan(job, a, delivery)
    if previous:
        require(dict(previous, mode="prepared", generation=1) == binding, "binding_changed")
    if results:
        saved, = results
        require(delivery and saved["version"] == job["latest_result_version"] == 1
                and saved["job_id"] == key and saved["result_hash"] == digest(saved["result"])
                and saved["status"] == job["status"] == COMPLETED, "result_conflict")
        detail = signed(a, delivery, binding, source, policy["actions"][p["action"]])
        require(detail and all(saved["result"].get(k) == v for k,v in dict(detail, handoff_id=binding["request_id"],
                request_id=a["request_id"], source_job_payload_sha256=job["payload_hash"],
                issue_id=a["issue_id"], action=p["action"], version=p["version"]).items())
                and (not previous or saved["event_id"] == binding["event_id"]), "receipt_mismatch")
        return dict(facts, stage="matched", event_id=saved["event_id"], result_hash=saved["result_hash"])
    require(job["latest_result_version"] == 0 and job["status"] == "PERSISTED", "missing_result")
    if mode == "observe" or (previous and previous["mode"] == "returned"):
        return dict(facts, stage="delivered" if delivery else "approved")
    require(policy.get("old_writer_stopped") is True and policy.get("cutover_ref"), "no_cutover")
    if mode == "drain" and not previous:
        return dict(facts, stage="approved")
    # A confirmed, already-owned delivery needs no write-gate round trip
    # until its current author, acknowledgement and Run support a report.
    detail = None
    if delivery and previous and previous["mode"] == mode:
        detail = signed(a, delivery, binding, source, policy["actions"][p["action"]])
        if not detail:
            return dict(facts, stage="delivered")
    call = connect(source, key, policy)
    current = previous or change(directory, None, binding)
    if mode == "drain" and current["mode"] != "drain":
        current = change(directory, current, dict(current, mode="drain", generation=current["generation"] + 1))
    handshake(call, current)
    if current["mode"] == "prepared":
        # The prepared fence now excludes both senders. Re-read after the last old call.
        fresh = resolve(source, job, policy)
        require(all(fresh.get(k) == v for k, v in a.items() if k != "comments")
                and source.delivery(fresh) == delivery
                and not any(c["parent_id"] == a["parent_id"] and "mention://" in c["content"]
                            and (not delivery or c["id"] != delivery["comment_id"])
                            for c in fresh["comments"]), "changed_during_prepare")
        current = change(directory, current, dict(current, mode="managed", generation=2))
        handshake(call, current)
    with closing(sqlite3.connect(root / "managed.db")) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS writes(job_id TEXT PRIMARY KEY, approval_key TEXT NOT NULL UNIQUE,
                    intent TEXT NOT NULL, report TEXT)""")
        row = db.execute("SELECT intent,report FROM writes WHERE job_id=?", (key,)).fetchone()
        intent = _json(dict(args=args, payload_hash=job["payload_hash"], principal=source.principal,
                            member=source.author, attested_at=a["attested_at"]))
        if row:
            require(row[0] == intent, "intent_changed")
        else:
            if not delivery:
                require(current["mode"] == mode == "managed" and not source.claimed(args), "no_new_delivery")
            with db:
                db.execute("INSERT INTO writes VALUES(?,?,?,NULL)", (key, _json([project,a["request_id"]]), intent))
        if not delivery:
            if row:
                # An intent alone never proves that the gateway did not receive it.
                # A separately verified pre-transport rejection can be released
                # exactly once, for this same immutable intent and binding only.
                require(not row[1] and mode == current["mode"] == "managed" and
                        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='verified_unsent'").fetchone()
                        and not source.claimed(args), "check_original_claim")
                with db:
                    consumed = db.execute("""UPDATE verified_unsent SET consumed_at=CURRENT_TIMESTAMP
                        WHERE job_id=? AND intent_sha256=? AND binding_sha256=? AND consumed_at IS NULL
                        AND reason='pre_transport_cutover_changed' AND evidence<>''""",
                        (key, hashlib.sha256(intent.encode()).hexdigest(), digest(current)))
                    require(consumed.rowcount == 1, "check_original_claim")
            response = call("multica-backend", "reply_issue_thread", args)
            require(response.get("status") == "confirmed" and response["receipt"]["author_id"] == source.author
                    and response["receipt"]["parent_id"] == a["parent_id"], "delivery_unverified")
            return dict(facts, stage="delivered", handoff_id=args["request_id"],
                        comment_id=response["receipt"]["comment_id"])
        if detail is None:
            detail = signed(a, delivery, binding, source, policy["actions"][p["action"]])
        if not detail:
            return dict(facts, stage="delivered")
        body = dict(detail, schema_version=2, source_job_payload_sha256=job["payload_hash"],
                    issue_id=a["issue_id"], action=p["action"], version=p["version"],
                    request_id=a["request_id"], handoff_id=args["request_id"], endpoint=binding["endpoint"])
        report = dict(job_id=key, event_id=binding["event_id"], status=COMPLETED, result=body)
        if row and row[1]:
            require(json.loads(row[1]) == report, "report_changed")
        else:
            with db:
                db.execute("UPDATE writes SET report=? WHERE job_id=?", (_json(report),key))
        call("mailbox", "publish_result", report)
        saved = call("mailbox", "get_result", {"job_id": key, "version": 1})
        _check_result(saved, report)
        return dict(facts, stage="matched", version=1, event_id=saved["event_id"], result_hash=saved["result_hash"])
