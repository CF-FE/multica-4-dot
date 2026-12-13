"""Reconcile signed-off artifacts independently of the original execution outcome."""
from hashlib import sha256
from types import SimpleNamespace

from .evidence import original_comment, attachment_metadata, bytes_for, require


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
