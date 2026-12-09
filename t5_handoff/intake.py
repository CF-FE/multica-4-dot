"""Build the parent marker, registration and mailbox arguments. No external writes."""
import argparse
import json
import re
import sys
from urllib.parse import urlsplit

from .managed import ROUTE_FIELDS, _json, _uuid
from .observe import Unverified, digest, require


STANDARD_ACTION = "business.approval-relay"
STANDARD_REQUEST_PREFIX = "t5-standard-"
_SCOPE_FIELDS = (("subject", "对象"), ("business_action", "拟请示的业务动作"), ("boundary", "边界"))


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
    base = enrollment.get("issue_base_url")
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
    prepared.update(sender=sender, issue_ref=f"{base}/{issue_id}#comment-{parent_id}",
                    target=dict(instance_id="tencent", workspace_id=workspace_id, project_id=project_id,
                                issue_id=issue_id, thread_id=root["id"], parent_id=parent_id,
                                target_type="agent", target_id=lead_id))
    return prepare(prepared)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--standard", action="store_true",
                        help="read request, enrollment, project, issue, and optional thread and parent_id")
    args = parser.parse_args()
    data = json.load(sys.stdin)
    if args.standard:
        try:
            output = prepare_standard(**data)
        except Unverified as exc:
            parser.error(str(exc))
    else:
        output = prepare(data)
    print(json.dumps(output, ensure_ascii=False, allow_nan=False))
