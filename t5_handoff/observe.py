"""Observe original T5 receipts. Only the private checkpoint is writable."""
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3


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


def scan(root, source, *, process=None):
    with (root / "lock").open("a") as lock, closing(sqlite3.connect(root / "state.db")) as db:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, hash TEXT NOT NULL, facts TEXT DEFAULT '{}', stage TEXT, error TEXT)""")
        cursor = db.execute("PRAGMA user_version").fetchone()[0]
        page = source.mail("events", str(cursor))
        with db:
            for event in page["events"]:
                require(event["cursor"] > cursor, "cursor")
                cursor = event["cursor"]
                if event["event_type"] == "JOB_PERSISTED" and event["job_id"].startswith("t5-"):
                    db.execute("INSERT OR IGNORE INTO jobs(id,hash) VALUES(?,?)",
                               (event["job_id"], event["data"]["payload_hash"]))
            require(cursor == page["next_cursor"] and cursor < 2**31, "cursor")
            db.execute(f"PRAGMA user_version={int(cursor)}")
        counts = {}
        latest = None
        attention = []
        for key, expected, raw in db.execute("SELECT id,hash,facts FROM jobs").fetchall():
            old = json.loads(raw)
            try:
                outcome = process(key, expected) if process and not old.get("event_id") and not page.get("has_more") else None
                if outcome is None:
                    facts, stage = reconcile(source, key, expected, old)
                else:
                    facts = dict(outcome)
                    stage = facts.pop("stage")
                    require(stage in {"pending", "approved", "delivered", "signed", "matched"}, "unconfirmed")
                require(all(facts.get(k) == v for k, v in old.items() if k != "version")
                        and facts["version"] >= old.get("version", 0), "changed")
            except Exception as exc:
                stage = "review"
                reason = str(exc) if isinstance(exc, Unverified) else type(exc).__name__
                with db:
                    db.execute("UPDATE jobs SET error=? WHERE id=?", (reason, key))
            else:
                with db:
                    db.execute("UPDATE jobs SET facts=?,stage=?,error=NULL WHERE id=?",
                               (json.dumps(facts), stage, key))
                if stage == "matched":
                    latest = dict(job_id=key, event_id=facts["event_id"], version=facts["version"],
                                  result_hash=facts["result_hash"])
            if stage != "matched":
                attention.append(key)
            counts[stage] = counts.get(stage, 0) + 1
        return dict(cursor=cursor, events=len(page["events"]), stages=counts, latest=latest,
                    attention=attention[:20], truncated=len(attention) > 20, has_more=page.get("has_more", False),
                    invocation=os.getenv("INVOCATION_ID"), release=Path(__file__).resolve().parents[1].name)
