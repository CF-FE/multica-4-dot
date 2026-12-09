"""Build the parent marker, registration and mailbox arguments. No external writes."""
import argparse
from datetime import datetime
import json
import re
import sys
from urllib.parse import urlsplit

from .managed import ROUTE_FIELDS, _json, _uuid
from .observe import Unverified, digest, require


STANDARD_ACTION = "business.approval-relay"
STANDARD_REQUEST_PREFIX = "t5-standard-"
_SCOPE_FIELDS = (("subject", "对象"), ("business_action", "拟请示的业务动作"), ("boundary", "边界"))


async def read_standard_enrollment(decisions, *, project_id, workspace_id, instance_id):
    """Ask the registrar's Decision Service connection for this exact project."""
    require(_uuid(project_id) and _uuid(workspace_id) and instance_id == "tencent", "standard_directory")
    scope = dict(project_id=project_id, workspace_id=workspace_id, instance_id=instance_id)
    allowed = await decisions("get_t5_enrollment", scope)
    required = set(scope) | {"recipient", "approvers", "issue_base_url", "actions", "source"}
    require(isinstance(allowed, dict) and required.issubset(allowed)
            and allowed.keys() <= required | {"registrars", "delegation_id", "eligible_after"}
            and all(allowed[name] == value for name, value in scope.items())
            and allowed["source"] in ("explicit", "workspace")
            and allowed["recipient"] == "cloud-dot"
            and isinstance(allowed["approvers"], list) and bool(allowed["approvers"])
            and all(_uuid(value) for value in allowed["approvers"])
            and isinstance(allowed.get("registrars", []), list)
            and all(isinstance(value, str) and value.strip() == value and value
                    for value in allowed.get("registrars", [])),
            "standard_enrollment_unverified")
    workspace_delegation(allowed)
    actions = allowed["actions"]
    require(isinstance(actions, dict) and isinstance(actions.get(STANDARD_ACTION), dict)
            and actions[STANDARD_ACTION].get("endpoint", "accepted") == "accepted",
            "standard_action_denied")
    _issue_base(allowed["issue_base_url"])
    return allowed


def workspace_delegation(enrollment):
    """Separate the new authority epoch from the legacy explicit and workspace projections."""
    if not ({"delegation_id", "eligible_after"} & enrollment.keys()):
        return None
    key = enrollment.get("delegation_id")
    instant = _aware_time(enrollment.get("eligible_after"))
    require(enrollment.get("source") == "workspace" and isinstance(key, str)
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}", key) and instant is not None,
            "standard_enrollment_unverified")
    return key, instant


def _aware_time(value):
    if not isinstance(value, str):
        return None
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        return None
    return instant if instant.utcoffset() is not None else None


def require_after_eligibility(value, delegation):
    if delegation is not None:
        instant = _aware_time(value)
        require(instant is not None, "standard_origin_time_unverified")
        require(instant > delegation[1], "standard_before_eligibility")


def _issue_base(base):
    require(isinstance(base, str), "standard_issue_base")
    try:
        parsed = urlsplit(base)
        valid = (parsed.scheme in ("http", "https") and parsed.hostname and parsed.username is None
                 and parsed.password is None and not parsed.fragment and not parsed.query
                 and (parsed.port is None or parsed.port > 0)
                 and re.fullmatch(r"/[A-Za-z0-9][A-Za-z0-9_-]*/issues", parsed.path)
                 and base == f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
                 and base.isprintable() and not any(ch.isspace() for ch in base))
    except ValueError:
        valid = False
    require(valid, "standard_issue_base")
    return base


def _standard_scope(request):
    lines = []
    for field, label in _SCOPE_FIELDS:
        value = request.get(field)
        require(isinstance(value, str) and value and value.strip() == value
                and all(ch.isprintable() or ch == "\n" for ch in value), "standard_scope")
        require(not any(marker in value.lower() for marker in ("mention:", "slash:", "audit-handoff:")),
                "standard_scope")
        lines.append(f"{label} {_json(value)}")
    return "\n".join(lines)


def validate_standard_scope(scope):
    """Recover the three explicit business fields from the canonical frozen text."""
    require(isinstance(scope, str), "standard_scope")
    lines = scope.split("\n")
    require(len(lines) == len(_SCOPE_FIELDS), "standard_scope")
    fields = {}
    for (field, label), line in zip(_SCOPE_FIELDS, lines):
        prefix = label + " "
        require(line.startswith(prefix), "standard_scope")
        try:
            fields[field] = json.loads(line[len(prefix):])
        except (ValueError, RecursionError):
            raise Unverified("standard_scope") from None
    require(scope == _standard_scope(fields), "standard_scope")
    return fields


def prepare(request):
    from .projects import envelope

    project = request["project_id"]
    request_id = request["request_id"]
    require(_uuid(project), "project_id")
    job_id = "t5-" + digest([project, request_id])
    endpoint = request.get("endpoint", "accepted")
    marker = envelope(job_id, request_id, request["action"], request["version"], request["scope"], endpoint)
    require(len(marker) <= 8192, "scope_too_long")
    if "target" not in request:
        return {"job_id": job_id, "parent_line": marker}
    target = request["target"]
    require(set(target) == set(ROUTE_FIELDS) and target["project_id"] == project
            and target["target_type"] == "agent" and target["instance_id"] == "tencent"
            and all(_uuid(target[k]) for k in (*ROUTE_FIELDS[1:6], "target_id")), "target")
    reference = request["issue_ref"]
    require(reference.endswith("#comment-" + target["parent_id"]), "parent")
    payload = dict(schema_version=1, origin_task_id=target["issue_id"], sender=request["sender"],
                   recipient="cloud-dot", report_route="task-mailbox:original-job", target=target,
                   content=request["scope"], action=request["action"], version=request["version"],
                   request_id=request_id, scope=request["scope"], endpoint=endpoint, issue_ref=reference)
    return {"open_approval_request": dict(project_id=project, request_id=request_id, issue_ref=reference, scope=marker),
            "submit_job": dict(job_id=job_id,payload=payload,payload_hash=digest(payload))}


def _standard_draft(request, workspace_id, project_id, issue_id):
    require(isinstance(request, dict) and set(request) ==
            {"request_key", "version", "subject", "business_action", "boundary"}, "standard_request")
    key = request["request_key"]
    require(isinstance(key, str) and key and key.strip() == key and key.isprintable() and len(key) <= 128,
            "standard_request_key")
    request_id = STANDARD_REQUEST_PREFIX + digest([workspace_id, project_id, issue_id, key])
    return dict(project_id=project_id, request_id=request_id, action=STANDARD_ACTION,
                version=request["version"], scope=_standard_scope(request), endpoint="accepted")


def read_standard_marker(body, project_id):
    """Return the unique canonical standard envelope on this original comment."""
    require(isinstance(body, str), "standard_original_scope")
    candidates = []
    for line in body.splitlines():
        if not line.lstrip().startswith("{") or not any(
                token in line for token in (STANDARD_REQUEST_PREFIX, STANDARD_ACTION)):
            continue
        try:
            data = json.loads(line)
        except (ValueError, RecursionError):
            raise Unverified("standard_original_scope") from None
        require(isinstance(data, dict) and set(data) == {"request_id", "job_id", "action", "endpoint",
                                                        "version", "scope"}
                and data["action"] == STANDARD_ACTION and data["endpoint"] == "accepted"
                and isinstance(data["request_id"], str)
                and re.fullmatch(STANDARD_REQUEST_PREFIX + r"[0-9a-f]{64}", data["request_id"]),
                "standard_original_scope")
        validate_standard_scope(data["scope"])
        prepared = {"project_id": project_id, **{key: value for key, value in data.items() if key != "job_id"}}
        draft = prepare(prepared)
        require(draft["parent_line"] == line and draft["job_id"] == data["job_id"], "standard_original_scope")
        candidates.append(prepared)
    require(len(candidates) == 1, "standard_original_scope")
    return candidates[0]


def prepare_standard(request, enrollment, project, issue, *, thread=None, parent_id=None):
    """Prepare one standard request using native directory and issue readbacks.

    The original workflow supplies its stable request_key. A material scope
    change needs a new key. Generate the frozen line before saving the request
    comment. After saving, pass the complete native thread and that comment's
    ID to derive the approval and mailbox arguments. Set request=None to
    recover those arguments solely from the saved standard request marker.
    The enrollment supplies its registered project_id and the trusted
    Decision Service issue_base_url. A scoped directory row must carry the
    workspace_id of the read that returned it.
    """
    require(all(isinstance(record, dict) for record in (enrollment, project, issue)),
            "standard_directory")
    project_id = project.get("id", project.get("project_id"))
    workspace_id = enrollment.get("workspace_id")
    issue_id = issue.get("id")
    lead_id = project.get("lead_id")
    require(all(_uuid(value) for value in (project_id, workspace_id, issue_id, lead_id))
            and project.get("project_id", project_id) == project_id
            and project.get("workspace_id") == workspace_id
            and project.get("lead_type") == "agent"
            and (issue.get("workspace_id"), issue.get("project_id")) == (workspace_id, project_id),
            "standard_directory")
    actions = enrollment.get("actions")
    rule = actions.get(STANDARD_ACTION) if isinstance(actions, dict) else None
    require(enrollment.get("project_id") == project_id
            and enrollment.get("instance_id") == "tencent" and enrollment.get("recipient") == "cloud-dot"
            and isinstance(rule, dict) and rule.get("endpoint", "accepted") == "accepted",
            "standard_enrollment")
    delegation = workspace_delegation(enrollment)
    if delegation is not None:
        require(project.get("archived_at") is None, "inactive_project")
    draft = _standard_draft(request, workspace_id, project_id, issue_id) if request is not None else None
    if thread is None and parent_id is None:
        require(draft is not None, "standard_request")
        return {"request_id": draft["request_id"], **prepare(draft)}

    require(isinstance(thread, dict) and _uuid(parent_id) and thread.get("complete") is True
            and (thread.get("instance_id"), thread.get("workspace_id"), thread.get("project_id"),
                 thread.get("issue_id")) == ("tencent", workspace_id, project_id, issue_id),
            "standard_thread")
    rows = thread.get("comments")
    require(isinstance(rows, list) and all(isinstance(row, dict) and _uuid(row.get("id"))
            and row.get("issue_id") == issue_id and "parent_id" in row for row in rows), "standard_thread")
    comments = {row["id"]: row for row in rows}
    roots = [row for row in rows if row["parent_id"] is None]
    require(len(comments) == len(rows) and len(roots) == 1 and parent_id in comments, "standard_thread")
    root = roots[0]
    parent = comments[parent_id]
    require(thread.get("thread_id") in (root["id"], parent_id)
            and all(row.get("type") == "comment" and "deleted_at" in row and row["deleted_at"] is None
                    for row in (root, parent)), "standard_thread")
    require_after_eligibility(parent.get("created_at"), delegation)
    anchor = parent_id
    seen = set()
    while anchor != root["id"]:
        require(_uuid(anchor) and anchor in comments and anchor not in seen, "standard_thread")
        seen.add(anchor)
        anchor = comments[anchor]["parent_id"]

    author = parent.get("author_id")
    sender = "multica-agent-" + lead_id
    registrars, approvers = enrollment.get("registrars", ()), enrollment.get("approvers", ())
    require(_uuid(author) and isinstance(registrars, (list, tuple)) and isinstance(approvers, (list, tuple)),
            "standard_registrar")
    if parent.get("author_type") == "agent":
        sender = "multica-agent-" + author
        require(author == lead_id or sender in registrars, "standard_registrar")
    else:
        require(parent.get("author_type") == "member" and author in approvers, "standard_registrar")
    prepared = read_standard_marker(parent.get("content"), project_id)
    require(draft is None or prepared == draft, "standard_original_scope")
    base = _issue_base(enrollment.get("issue_base_url"))
    prepared.update(sender=sender, issue_ref=f"{base}/{issue_id}#comment-{parent_id}",
                    target=dict(instance_id="tencent", workspace_id=workspace_id, project_id=project_id,
                                issue_id=issue_id, thread_id=root["id"], parent_id=parent_id,
                                target_type="agent", target_id=lead_id))
    return prepare(prepared)


def verify_standard_registration(arguments, receipt, delegation):
    """Match an independently read receipt and recover its original eligibility boundary."""
    original = arguments["open_approval_request"]
    job = arguments["submit_job"]
    require(isinstance(receipt, dict) and receipt.get("status") in ("pending", "approved", "declined")
            and receipt.get("opened_by") == job["payload"]["sender"]
            and all(receipt.get(key) == value for key, value in original.items()), "approval_registration_mismatch")
    if delegation is None:
        return None
    frozen = workspace_delegation(dict(source="workspace", delegation_id=receipt.get("delegation_id"),
                                       eligible_after=receipt.get("eligible_after")))
    require(frozen[0] == delegation[0] and frozen[1] <= delegation[1], "standard_enrollment_changed")
    require_after_eligibility(receipt.get("opened_at"), frozen)
    return frozen


async def prepare_live_standard(request, enrollment, project, issue, *, decisions, thread=None, parent_id=None):
    """Use the current period for new work and the original approval's period for a verified retry."""
    delegation = workspace_delegation(enrollment)
    try:
        return prepare_standard(request, enrollment, project, issue, thread=thread, parent_id=parent_id), delegation
    except Unverified as error:
        if str(error) != "standard_before_eligibility":
            raise
    # A later project edit can move the live enrollment time. Recover only an
    # independently authorized, existing registration of this exact original.
    base = {key: value for key, value in enrollment.items() if key not in ("delegation_id", "eligible_after")}
    arguments = prepare_standard(request, base, project, issue, thread=thread, parent_id=parent_id)
    original = arguments["open_approval_request"]
    try:
        receipt = await decisions("get_approval_request", {key: original[key] for key in ("project_id", "request_id")})
    except Exception as error:
        if getattr(error, "code", None) not in ("not_found", "forbidden_scope"):
            raise
        raise Unverified("standard_before_eligibility") from None
    frozen = verify_standard_registration(arguments, receipt, delegation)
    return prepare_standard(request, {**enrollment, "eligible_after": frozen[1].isoformat()},
                            project, issue, thread=thread, parent_id=parent_id), frozen


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--standard", action="store_true",
                        help="preview a marker from offline request, enrollment, project and issue snapshots")
    args = parser.parse_args()
    data = json.load(sys.stdin)
    if args.standard:
        try:
            require(isinstance(data, dict) and set(data) == {"request", "enrollment", "project", "issue"},
                    "standard_preview_only")
            output = {"preview": True, **prepare_standard(**data)}
        except Unverified as exc:
            parser.error(str(exc))
    else:
        if (data.get("action") == STANDARD_ACTION
                or str(data.get("request_id", "")).startswith(STANDARD_REQUEST_PREFIX)):
            parser.error("standard_live_entry_required")
        output = prepare(data)
    print(json.dumps(output, ensure_ascii=False, allow_nan=False))
