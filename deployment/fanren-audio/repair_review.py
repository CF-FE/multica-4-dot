"""Deliver one repair copy to the frozen reviewer. No business adoption or quota writes."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from production_cycle.engine import require
from production_cycle.evidence import native_id, attachment_metadata


def _bytes(host, row, name, expected):
    items = [a for a in row.get("attachments") or [] if a["filename"] == name]
    require(len(items) == 1, "check original review attachment")
    item = items[0]
    attachment_metadata(host.thread, row, item["id"], item["content_type"])
    require(item["size_bytes"] == len(expected), "review attachment length changed")
    with TemporaryDirectory(dir=host.root/"cycle/locks") as tmp:
        result = host.native("attachment", "download", item["id"], "-o", tmp)
        path = Path(tmp)/name
        require(result["id"] == item["id"] and path.resolve() == path and path.read_bytes() == expected,
                "review attachment changed")


def _confirm(host, row, body, files, reviewer):
    require(row["issue_id"] == host.issue and row["author_type"] == "agent"
            and row["author_id"] == host.agent and row["revision"] == 1 and not row.get("deleted_at")
            and row["content"].strip() == body and host.thread.in_scope(row)
            and len(row.get("attachments") or []) == len(files), "review comment drift; reconcile")
    runs = host.native("issue", "runs", host.issue)
    original = [r for r in runs if r["id"] == row["source_task_id"] and r["agent_id"] == host.agent
                and r["issue_id"] == host.issue and r["workspace_id"] == host.site.workspace_id]
    require(len(original) == 1 and row["parent_id"] == (
        original[0].get("trigger_comment_id") or host.site.origin.parent_comment_id), "wrong review parent")
    for name, expected in files.items():
        _bytes(host, row, name, expected)
    linked = [r["id"] for r in runs if r["agent_id"] == reviewer and r["issue_id"] == host.issue
              and r["workspace_id"] == host.site.workspace_id and
              (r.get("trigger_comment_id") == row["id"] or row["id"] in (r.get("delivered_comment_ids") or []))]
    return dict(status="review_linked" if len(linked) == 1 else "reconcile",
                comment_id=row["id"], runs=linked)


def deliver(host, decision):
    """Uncertain delivery only permits readback. Source and successor Runs share this marker."""
    source = decision["source"]
    registration = native_id(source["registration_id"])
    repair = decision["repair"]
    digest = repair["candidate"]["artifact_sha256"]
    require(sha256(decision.wav).hexdigest() == digest == repair["repair"]["candidate_sha256"]
            and repair["repair"]["source_sha256"] == source["artifact_sha256"],
            "repair provenance changed")
    reviewer = native_id(decision["reviewer_id"])
    require(reviewer != host.agent and reviewer == host.prep["reviewer_id"], "review assignment changed")
    key = str(uuid5(NAMESPACE_URL, "/".join(("pause-review-v1", host.site.workspace_id,
              host.site.project_id, host.issue, registration, source["artifact_sha256"]))))
    marker = "FANREN-PAUSE/1 " + key
    manifest = dict(scope="review_copy_only", source=source, registration_id=registration,
                    issue_id=host.issue, unit_id=host.site.unit_id, project_id=host.site.project_id,
                    reviewer_id=reviewer, policy_sha256=decision["policy_sha256"], measurements=repair)
    detail = json.dumps(manifest, ensure_ascii=False, sort_keys=True, indent=2).encode()
    files = {"pause-review.wav": decision.wav, "pause-review.json": detail}
    body = (f"[@同版独审](mention://agent/{reviewer})\n{marker}\n"
            f"请仅听核停顿修复副本 {digest}，原登记 {registration}，"
            f"执行原帖 {source['execution_comment_id']}，原音 {source['artifact_sha256']}。"
            f"核查清单 SHA-256 {sha256(detail).hexdigest()}。"
            "先核本摘要在途及既有回件。未听才沿原授权离线独审，核字音、断句、切口、角色与接话，"
            "标明模型与真人覆盖。超限或缺证回具体待核项，不裁短。"
            f"以原生具名通知交还负责人 {host.agent}。仅审副本，不改原退件，不代签、不重录、不领额、不装配。")
    root = host.root/"cycle/locks"
    intent = root/("pause-"+key+".intent")
    host.assert_run()
    host.check_policy()
    require((host.root/"cycle/locks").resolve() == root, "review directory changed")
    rows = host.native("issue", "comment", "list", host.issue, "--full")
    existing = [c for c in rows if marker in (c.get("content") or "").splitlines()
                and c.get("author_id") == host.agent and c.get("author_type") == "agent"]
    if existing:
        require(len(existing) == 1, "ambiguous repair handoff")
        host.thread = host.pilot.thread(host.site)
        return _confirm(host, existing[0], body, files, reviewer)
    if intent.exists() or any(digest in (c.get("content") or "") for c in rows):
        return dict(status="reconcile", key=key)
    from role_adapter import selected
    match = selected(host, registration)
    if match:
        return match
    # Do not supersede a manual review copy from the same original.
    if any(source["artifact_sha256"] in (c.get("content") or "")
           and c["id"] != source["execution_comment_id"] and "停顿修复" in c["content"]
           and (c.get("attachments") or []) for c in rows):
        return dict(status="reconcile", key=key)
    project = host.native("project", "get", host.site.project_id)
    require(project["lead_id"] == host.agent and project["lead_type"] == "agent"
            and project["workspace_id"] == host.site.workspace_id and not project.get("archived_at"),
            "owner changed before review")
    assigned = host.native("agent", "get", reviewer)
    require(assigned["id"] == reviewer and assigned["workspace_id"] == host.site.workspace_id
            and assigned["archived_at"] is None, "reviewer unavailable")
    current = host.pilot.current(registration, "/outcome")
    require(current["status"] == "not_met" and current["reference"]["registration_id"] == registration
            and current["reference"]["revision"] == source["observation_revision"], "source observation changed")
    # The author of this very observation can still be unwinding their Run.
    # A new directed reply is then delivered by the native queue. Never steal
    # unrelated in-flight review work.
    previous_run = host.thread.comments[source["verification_comment_id"]].get("source_task_id")
    if any(r["agent_id"] == reviewer and (not previous_run or r["id"] != previous_run)
           for r in host.native("issue", "runs", host.issue, "--active")):
        return dict(status="reconcile", key=key)
    with TemporaryDirectory(dir=root) as tmp:
        args = []
        for name, data in files.items():
            file = Path(tmp)/name
            file.write_bytes(data)
            args.extend(("--attachment", str(file)))
        host.assert_run()
        host.check_policy()
        try:
            with intent.open("x") as f:
                json.dump(dict(key=key, run=host.run, parent=host.parent, reviewer=reviewer, sha256=digest), f)
                f.flush()
                os.fsync(f.fileno())
        except FileExistsError:
            return dict(status="reconcile", key=key)
        sent = host.native("issue", "comment", "add", host.issue, "--parent", host.parent,
                           "--idempotency-key", key, "--content", body, "--allow-external-file", *args)
        host.thread = host.pilot.thread(host.site)
        row = host.thread.comments[sent["id"]]
        require(row["source_task_id"] == host.run and row["parent_id"] == host.parent, "wrong dispatch source")
        return _confirm(host, row, body, files, reviewer)
