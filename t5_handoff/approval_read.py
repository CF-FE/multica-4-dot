"""Read T5 approval and native thread evidence using the existing service identity."""

from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3

import httpx

from decision_service.errors import APIError
from decision_service.settings import ApprovalProjectSettings
from decision_service.v2_approvals import (
    ISSUE_LINK, UUID_PATTERN, _native_client, _native_get, _receipt,
    _workspace_approval_members,
)
from multica_backend.native_operations import NativeOperationError, NativeOperations


_CONFIG = Path("/etc/decision-service/config.json")
_REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}")
_COMMENT_PAGE_BYTES = 2 * 1024 * 1024


class ApprovalReadError(RuntimeError):
    """Keep an original job pending when its authority or native evidence is incomplete."""


class _ThreadReader:
    # Use the same composite pagination and parent-chain checks as the gateway.
    # Borrow only the read operation, with a pinned Decision Service GET client.
    read = NativeOperations._read_thread

    def __init__(self, client, workspace_id):
        self._http = self
        self._client = client
        self._workspace_id = workspace_id

    def request(self, method, path, *, workspace_id, incomplete_headers, response_headers):
        if method != "GET" or workspace_id != self._workspace_id:
            raise ApprovalReadError("thread_scope_mismatch")
        with self._client.stream("GET", path) as response:
            response.raise_for_status()
            if any(name in response.headers for name in incomplete_headers):
                raise ApprovalReadError("incomplete_thread")
            body = bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body) > _COMMENT_PAGE_BYTES:
                    raise ApprovalReadError("incomplete_thread")
            for name in response_headers:
                response_headers[name] = response.headers.get(name)
        return json.loads(body)


def _approval_row(db_path, project_id, request_id):
    if not db_path.is_absolute():
        raise ApprovalReadError("approval_config_invalid")
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            row = db.execute(
                """SELECT project_id, request_id, issue_ref, issue_id, scope, opened_by, opened_at,
                          decision, approver_id, reply_ref, attested_by, attested_at
                   FROM v2_approval_requests WHERE request_id = ? AND project_id = ?""",
                (request_id, project_id),
            ).fetchone()
    except sqlite3.Error:
        raise ApprovalReadError("approval_ledger_unavailable") from None
    if row is None:
        raise ApprovalReadError("approval_not_found")
    return row


def read_approval(project_id, request_id, *, instance_id="tencent", config_path=_CONFIG, projection=None):
    """Return the exact approval receipt and its verified native context.

    The caller supplies the project and request IDs for lookup only. The service's
    configured project scope and persisted receipt supply the native binding.
    """
    if (not isinstance(project_id, str) or not re.fullmatch(UUID_PATTERN, project_id)
            or not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id)
            or not isinstance(instance_id, str) or not instance_id.strip()):
        raise ApprovalReadError("approval_lookup_invalid")
    try:
        config = json.loads(Path(config_path).read_bytes()) if projection is None else projection
        source = config["approval_projects"].get(project_id)
        if source is None:
            raise ApprovalReadError("approval_project_unavailable")
        policy = ApprovalProjectSettings.model_validate(source)
        db_path = Path(config["db_path"])
        timeout = config.get("timeout_seconds", 10)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise ApprovalReadError("approval_config_invalid") from None

    row = _approval_row(db_path, project_id, request_id)
    receipt = _receipt(row)
    issue_id = row["issue_id"]
    prefix = f"{str(policy.web_origin).rstrip('/')}/{policy.workspace_slug}/issues/"
    issue_ref = receipt["issue_ref"]
    match = ISSUE_LINK.fullmatch(issue_ref[len(prefix):]) if issue_ref.startswith(prefix) else None
    if not match or not match.group("comment") or not re.fullmatch(UUID_PATTERN, issue_id):
        raise ApprovalReadError("approval_origin_unverified")
    parent_id = match.group("comment")
    try:
        with _native_client(policy, timeout, field="issue_ref") as client:
            project, _ = _native_get(client, f"/api/projects/{project_id}")
            if (project.get("id"), project.get("workspace_id")) != (project_id, policy.workspace_id):
                raise ApprovalReadError("approval_project_changed")
            if project.get("archived_at") or project.get("archived") or project.get("status") == "archived":
                raise ApprovalReadError("project_archived")
            lead_type, lead_id = project.get("lead_type"), project.get("lead_id")
            if lead_type not in ("agent", "member") or not isinstance(lead_id, str):
                raise ApprovalReadError("approval_lead_unverified")
            if not re.fullmatch(UUID_PATTERN, lead_id):
                raise ApprovalReadError("approval_lead_unverified")
            issue, _ = _native_get(client, f"/api/issues/{issue_id}")
            if ((issue.get("id"), issue.get("workspace_id"), issue.get("project_id"))
                    != (issue_id, policy.workspace_id, project_id)
                    or match.group("issue") not in (issue_id, issue.get("identifier"))):
                raise ApprovalReadError("approval_origin_unverified")
            if receipt["status"] in ("approved", "declined"):
                if not all(receipt.get(key) for key in ("attested_by", "attested_at", "approver_id", "reply_ref")):
                    raise ApprovalReadError("approval_attestation_unverified")
                if receipt["approver_id"] not in _workspace_approval_members(client, policy):
                    raise ApprovalReadError("approval_approver_unverified")
            comments = _ThreadReader(client, policy.workspace_id).read(policy.workspace_id, issue_id, parent_id)
    except (APIError, NativeOperationError) as exc:
        raise ApprovalReadError(exc.code) from None
    except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError, OSError):
        raise ApprovalReadError("approval_native_evidence_unavailable") from None

    root = next(item for item in comments if item["parent_id"] is None)
    return dict(receipt, issue_id=issue_id, identifier=issue.get("identifier"), issue_status=issue.get("status"),
                workspace_id=policy.workspace_id, instance_id=instance_id,
                parent_id=parent_id, thread_id=root["id"], lead_id=lead_id, lead_type=lead_type,
                complete=True, comments=comments)
