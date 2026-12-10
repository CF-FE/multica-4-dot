"""Shared original-route evidence and receipt checks for the managed Worker."""

from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from uuid import UUID

from .observe import digest, require


COMPLETED = "REPORTED_COMPLETED"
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


def _check_result(saved, frozen):
    require(all(saved.get(key) == value for key, value in frozen.items())
            and saved.get("version") == 1 and saved.get("result_hash") == digest(frozen["result"]),
            "mailbox_result_conflict")
