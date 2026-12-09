"""T5 bindings for one existing Dot poll, using host-managed MCP connections."""

from contextlib import AsyncExitStack, asynccontextmanager
import json
import os
from pathlib import Path
import subprocess

from decision_service.dot_poll import PollError, mcp_connection
from decision_service.storage import digest

from .intake import (STANDARD_ACTION, STANDARD_REQUEST_PREFIX, prepare_live_standard, read_standard_enrollment,
                     verify_standard_registration, workspace_delegation)
from .observe import Unverified


@asynccontextmanager
async def registrar_connection():
    """Reuse the project's existing Decision Service endpoint and registrar identity."""
    url = os.environ.get("DECISION_SERVICE_URL", "").rstrip("/")
    token = os.environ.get("DECISION_SERVICE_TOKEN", "")
    if (not url or not token or not all(33 <= ord(char) <= 126 for char in token)):
        raise PollError("registrar_credentials_unavailable")
    endpoint = url if url.endswith("/mcp") else url + "/mcp"
    body_error = None
    try:
        async with mcp_connection(endpoint, token, 30) as decisions:
            try:
                yield decisions
            except Exception as error:
                # Let the MCP task group close normally before passing the call error to the registrar.
                body_error = error
    except ExceptionGroup:
        if body_error is None:
            raise PollError("registrar_connection_unavailable") from None
    if body_error is not None:
        raise body_error


async def register_standard(decisions, mailbox, *, project, issue, thread, parent_id, read_origin=None):
    """Project registrar only. Resume from the original native parent after a lost ACK."""
    if not isinstance(issue, dict) or not issue.get("status") or issue["status"] in ("done", "cancelled"):
        raise PollError("inactive_issue")
    if not isinstance(thread, dict):
        raise PollError("standard_thread")

    async def prepare():
        try:
            enrollment = await read_standard_enrollment(decisions, project_id=issue.get("project_id"),
                                                        workspace_id=issue.get("workspace_id"),
                                                        instance_id=thread.get("instance_id"))
            authority = workspace_delegation(enrollment)
            current_project, current_issue, current_thread = project, issue, thread
            if authority is not None:
                if read_origin is None:
                    from .standard import read_current_origin
                else:
                    read_current_origin = read_origin
                try:
                    current_project, current_issue, current_thread = await read_current_origin(
                        workspace_id=issue["workspace_id"], issue_id=issue["id"], parent_id=parent_id,
                        instance_id=enrollment["instance_id"])
                except (OSError, ValueError, KeyError, subprocess.SubprocessError):
                    raise PollError("standard_origin_unavailable") from None
                if (not isinstance(current_issue, dict) or current_issue.get("id") != issue["id"]
                        or not current_issue.get("status") or current_issue["status"] in ("done", "cancelled")):
                    raise PollError("standard_origin_changed")
            return await prepare_live_standard(None, enrollment, current_project, current_issue, decisions=decisions,
                                               thread=current_thread, parent_id=parent_id)
        except Unverified as exc:
            raise PollError(str(exc)) from None

    params, authority = await prepare()
    original = params["open_approval_request"]
    query = {k: original[k] for k in ("project_id", "request_id")}
    # Open is idempotent for the same frozen scope and returns a pending view
    # even on replay. Only the separate read supplies the current disposition.
    try:
        await decisions("open_approval_request", original)
    except (TimeoutError, PollError) as exc:
        if isinstance(exc, PollError) and str(exc) != "mcp_call_unconfirmed":
            raise
    receipt = await decisions("get_approval_request", query)
    job = params["submit_job"]
    try:
        frozen = verify_standard_registration(params, receipt, authority)
        current, current_authority = await prepare()
        if (current != params or (authority is None) != (current_authority is None)
                or (authority is not None and current_authority[0] != authority[0])):
            raise PollError("standard_enrollment_changed")
        if current_authority is not None:
            # The current project grant may still allow new work after a
            # native eligibility change invalidates this particular request.
            current_receipt = await decisions("get_approval_request", query)
            if verify_standard_registration(current, current_receipt, current_authority) != frozen:
                raise PollError("standard_enrollment_changed")
    except Unverified as exc:
        raise PollError(str(exc)) from None
    try:
        return await _submit_request(mailbox, job["job_id"], job["payload"])
    except (TimeoutError, PollError) as exc:
        if isinstance(exc, PollError) and str(exc) != "mcp_call_unconfirmed":
            raise
        saved = await mailbox("get_job", {"job_id": job["job_id"]})
        if any(saved.get(k) != value for k, value in job.items()):
            raise PollError("mailbox_submission_unconfirmed") from exc
        return saved


async def submit_request(mailbox, job_id, payload):
    """Project-side operation. Reusing the original job ID and body is required."""
    if (payload.get("action") == STANDARD_ACTION
            or str(payload.get("request_id", "")).startswith(STANDARD_REQUEST_PREFIX)):
        raise PollError("standard_live_entry_required")
    return await _submit_request(mailbox, job_id, payload)


async def _submit_request(mailbox, job_id, payload):
    expected = digest(payload)
    args = {"job_id": job_id, "payload": payload, "payload_hash": expected}
    await mailbox("submit_job", args)
    saved = await mailbox("get_job", {"job_id": job_id})
    if (saved.get("job_id") != job_id or saved.get("payload_hash") != expected
            or digest(saved.get("payload")) != expected):
        raise PollError("mailbox_submission_unconfirmed")
    return saved


def read_bindings(path):
    config = json.loads(path.read_bytes())
    if not isinstance(config, dict) or not isinstance(config.get("requests"), list):
        raise PollError("invalid_t5_config")
    for name in ("recipient", "principal", "member_id", "mailbox_subject"):
        if not isinstance(config.get(name), str) or not config[name].strip():
            raise PollError("invalid_t5_identity")
    grants = {}
    for entry in config["requests"]:
        if not isinstance(entry, dict) or not isinstance(entry.get("job_id"), str):
            raise PollError("invalid_t5_request")
        if entry["job_id"] in grants:
            raise PollError("duplicate_t5_request")
        grants[entry["job_id"]] = entry
    return config, grants


@asynccontextmanager
async def connect(state):
    """--factory t5_handoff.host:connect. Never obtain authority or URLs from a job."""
    path = Path(os.environ["T5_HOST_CONFIG"])
    config, enrolled = read_bindings(path)
    async with AsyncExitStack() as stack:
        async def channel(name, token_name):
            token = os.environ.get(token_name, "")
            if not token or not all(33 <= ord(char) <= 126 for char in token):
                raise PollError("dot_role_credentials_unavailable")
            return await stack.enter_async_context(mcp_connection(config[name], token, 30))

        mailbox = await channel("mailbox_url", "T5_MAILBOX_TOKEN")
        identity = await mailbox("whoami", {})
        if identity.get("service") != "task-mailbox" or identity.get("subject") != config["mailbox_subject"]:
            raise PollError("mailbox_identity_changed")
        multica = await channel("multica_url", "MULTICA_DOT_TOKEN")
        # A missing approval connection must not block reconciliation of a proven delivery.
        g8 = None
        audit = None

        async def decision(name, args):
            nonlocal g8, audit
            if name == "get_v2_audit":
                if audit is None:
                    audit = await channel("audit_url", "DECISION_DOT_TOKEN")
                return await audit(name, args)
            if g8 is None:
                g8 = await channel("g8_url", "T5_G8_TOKEN")
            return await g8(name, args)

        async def resolve(job):
            current, requests = read_bindings(path)
            if any(current.get(k) != v for k, v in config.items() if k != "requests"):
                raise PollError("t5_route_changed")
            entry = requests.get(job["job_id"])
            if not entry or entry["payload_hash"] != job["payload_hash"]:
                return None
            if job["payload"]["origin_task_id"] != entry["issue_id"]:
                raise PollError("origin_issue_mismatch")
            return entry

        yield dict(recipient=config["recipient"], principal=config["principal"], enrolled=frozenset(enrolled),
                   member_id=config["member_id"], mailbox=mailbox, multica=multica,
                   decision=decision, resolve=resolve)
