"""Reconcile signed-off artifacts independently of the original execution outcome."""
from hashlib import sha256
import subprocess
from types import SimpleNamespace

from .evidence import original_comment, attachment_metadata, bytes_for, require


def continue_signed(proof, inspect, apply):
    """Adapters must read the authoritative index and atomically reject a changed base."""
    def checked(result):
        require(result["issue_id"] == proof["issue_id"] and result["receipt"] == proof["owner_comment"]
                and result["selections"] == proof["choice"]["selections"] and result["index_sha256"],
                "different signed selection")
        return result

    plan = checked(inspect())
    if plan["status"] == "already_applied":
        return plan
    require(plan["status"] == "preview", "unknown publication state")
    try:
        result = apply()
    except (OSError, subprocess.SubprocessError, ValueError):
        # A missing ACK may follow a committed rename. Never invoke apply a second time.
        result = checked(inspect())
        if result["status"] != "already_applied":
            raise
    require(checked(result)["status"] in ("applied", "already_applied")
            and result["index_sha256"] == plan["index_sha256"], "publication differs from preview")
    return result


def derivative_review(workspace, issue, rows, runs, *, package, requester, reviewers, owner, pin):
    """Verify the independent review's origin. Only the signed selection grants adoption."""
    thread, row = pinned_comment(workspace, issue, rows, pin)
    request = rows[pin["parent_id"]]
    thread.in_scope = lambda c: c["parent_id"] == package
    original_comment(thread, request["id"])
    run, = [r for r in runs if r["id"] == pin["run_id"]]
    actor = pin["author_id"]
    require(request["author_type"] == "member" and request["author_id"] == requester
            and pin["author_type"] == "agent" and actor in reviewers and actor != owner
            and f"mention://agent/{actor})" in request["content"]
            and run["agent_id"] == actor and run["trigger_comment_id"] == request["id"]
            and run["status"] == "completed" and run["workspace_id"] == workspace
            and run["issue_id"] == issue, "independent review not bound to original package")
    return row


def pinned_comment(workspace, issue, comments, pin):
    """A reviewed source may live on another branch of this same issue. No write authority."""
    thread = SimpleNamespace(site=SimpleNamespace(task_id=issue, workspace_id=workspace),
                             comments=comments, in_scope=lambda x: x["parent_id"] == pin["parent_id"])
    row = original_comment(thread, pin["id"], pin["author_id"] if pin["author_type"] == "agent" else None)
    require((row["author_type"], row["author_id"], row.get("source_task_id"), sha256(row["content"].encode()).hexdigest())
            == (pin["author_type"], pin["author_id"], pin["run_id"], pin["sha256"]), "source comment changed")
    return thread, row


def verified_receipt(workspace, issue, comments, binding, read):
    thread, row = pinned_comment(workspace, issue, comments, binding["receipt"])
    meta = attachment_metadata(thread, row, binding["attachment_id"], "application/json")
    return bytes_for(meta, read, 2_000_000, expected_sha256=binding["receipt_sha256"])


def reconcile(binding, observed):
    """A hold is never a new observation, approval, eligibility result or paid action."""
    require(observed["receipt_sha256"] == binding["receipt_sha256"]
            and observed["adopted"] == binding["sha256"] == observed["artifact_sha256"]
            and observed["raw_sha256"] == binding["raw_sha256"], "selected artifact drift")
    return dict(status="adopted_existing", registration_id=binding["registration_id"],
                original_version=binding["artifact_version"], selected_version=binding["version"],
                source_sha256=binding["raw_sha256"], selected_sha256=binding["sha256"],
                receipt_sha256=binding["receipt_sha256"], receipt_comment=binding["receipt"]["id"],
                source_job=observed["source_job"], slot_id=binding["slot"], scope="internal_assembly_only")
