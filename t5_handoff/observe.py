"""Reconcile original T5 pilot receipts through read-only evidence."""
import hashlib
import json


def digest(value):
    wire = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(wire.encode()).hexdigest()


class Unverified(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Unverified(reason)


def reconcile(source, job_id, expected, old, *, snapshot=None):
    if snapshot is None:
        snapshot = source.mail("job", job_id)
    job, results = snapshot["job"], snapshot["results"]
    p = job["payload"]
    require(job["job_id"] == job_id and digest(p) == expected == job["payload_hash"], "digest")
    require(not job["cancel_requested"] and p["sender"] == "mac-work" and p["recipient"] == "cloud-dot"
            and p["report_route"] == "task-mailbox:original-job" and p["schema_version"] == 1
            and (p["action"], p["version"], p["endpoint"]) == ("t5-receipt-check", "v1", "accepted")
            and p["target"]["project_id"] == source.project, "outside_pilot")
    a = source.approval(p["request_id"])
    target = {k: a[k] for k in ("instance_id", "workspace_id", "project_id", "issue_id", "thread_id", "parent_id")}
    target.update(target_type=a["lead_type"], target_id=a["lead_id"])
    require(a["complete"] and target == p["target"] and a["issue_id"] == p["origin_task_id"]
            and a["lead_type"] == "agent" and a["opened_by"] == "multica-agent-" + a["lead_id"]
            and all(a[k] == p[k] for k in ("request_id", "scope", "issue_ref")), "binding")
    parent, = [c for c in a["comments"] if c["id"] == a["parent_id"]]
    body = parent["content"]
    require(parent["author_type"] == "member" and parent["author_id"] == source.approver
            and a["scope"] in body and "job_id=" + job_id + "，" in body
            and "request_id=" + a["request_id"] + "。" in body, "origin")
    facts = {"request_id": a["request_id"], "version": job["latest_result_version"]}
    if a["status"] == "pending":
        return facts, "pending"
    require(a["attested_by"] == "g8-private-approval" and a["approver_id"] == source.approver
            and a["status"] == a["decision"] == "approved", "not_approved")
    a["gateway_principal"] = source.principal
    if "handoff_id" in old:
        a["handoff_id"] = old["handoff_id"]
    delivery = source.delivery(a)
    if delivery is None:
        return facts, "approved"
    require(delivery["author_id"] == source.author, "author")
    facts.update(handoff_id=delivery["handoff_id"], comment_id=delivery["comment_id"])
    replies = [c for c in a["comments"] if c["parent_id"] == facts["comment_id"]
               and c["author_id"] == a["lead_id"] and c["author_type"] == "agent"
               and c["type"] == "comment" and not c.get("deleted_at")
               and c["content"].startswith("audit-handoff-accepted ")]
    if not replies:
        return facts, "delivered"
    require(len(replies) == 1 and json.loads(replies[0]["content"].split(" ", 1)[1]) == {
        "handoff_id": facts["handoff_id"], "action": p["action"], "version": p["version"],
        "next_step": "仅归还本次签收回执，不做任何业务动作"}, "signature")
    facts["signature_id"] = replies[0]["id"]
    require(len(results) == facts["version"], "version")
    if not results:
        return facts, "signed"
    result, = results
    require(result["job_id"] == job_id and result["version"] == 1 and result["event_id"]
            and result["result_hash"] == digest(result["result"]), "receipt_hash")
    facts.update(event_id=result["event_id"], result_hash=result["result_hash"])
    expected_result = dict(action=p["action"], version=p["version"], request_id=p["request_id"],
                           issue_id=a["issue_id"], accepted_by=a["lead_id"], handoff_id=facts["handoff_id"],
                           acceptance_comment_id=facts["signature_id"], dispatch_comment_id=facts["comment_id"],
                           source_job_payload_sha256=expected, schema_version=1, business_status="completed",
                           scope="T5 原线程签收验证，非业务验收")
    require(result["status"] == job["status"] == "REPORTED_COMPLETED"
            and all(result["result"].get(k) == v for k, v in expected_result.items()), "receipt_binding")
    return facts, "matched"
