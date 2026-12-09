"""Verify an existing delivery against the original Backend action journal."""

from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from multica_backend.action_journal import ActionJournal


DEFAULT_ACTION_JOURNAL = Path("/var/lib/multica-backend/actions.sqlite3")
_HEADER = re.compile(
    r"\[@审计接手人\]\(mention://(?P<target_type>agent|member)/(?P<target_id>[0-9a-f-]+)\)\n"
    r"`audit-handoff:(?P<handoff_id>[0-9a-f-]+):(?P<key>[0-9a-f-]+)`"
)


class DeliveryUnverified(ValueError):
    """A possible delivery cannot be attributed to this approval and scope."""


def _canonical_uuid(value):
    if not isinstance(value, str):
        return False
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _contains_reference(body, value):
    return re.search(r"(?<![A-Za-z0-9._:/-])" + re.escape(value) + r"(?![A-Za-z0-9._:/-])", body)


def _decision_binding(body, approval):
    for line in body.splitlines():
        if not line.startswith("{"):
            continue
        try:
            evidence = json.loads(line)
        except ValueError:
            continue
        if (isinstance(evidence, dict)
                and all(evidence.get(key) == approval[key] for key in
                        ("request_id", "scope", "decision", "reply_ref"))):
            return True
    decision = approval["decision"]
    return (approval["scope"] in body and bool(_contains_reference(body, approval["reply_ref"]))
            and bool(re.search(r"核证为\s*" + decision + r"(?![A-Za-z0-9._:-])", body)))


def read_delivery(approval, *, state_path=DEFAULT_ACTION_JOURNAL):
    """Return the unique confirmed delivery, or None before a matching comment appears.

    A complete authoritative thread is required. A visible delivery that cannot
    be verified raises DeliveryUnverified. An unavailable journal raises its
    SQLite error so the caller can retain the open obligation.
    """
    if approval.get("status") == "pending":
        return None
    decision = approval.get("decision")
    if decision not in ("approved", "declined") or approval.get("status") != decision:
        raise DeliveryUnverified("approval decision unavailable")
    if approval.get("complete") is not True or not isinstance(approval.get("comments"), list):
        raise DeliveryUnverified("complete original thread required")

    issue_id = approval["issue_id"]
    workspace_id = approval["workspace_id"]
    project_id = approval["project_id"]
    instance = approval["instance_id"]
    reference = urlsplit(approval["issue_ref"])
    parent_id = reference.fragment.removeprefix("comment-")
    thread_id = approval.get("thread_id", parent_id)
    lead_type, lead_id = approval["lead_type"], approval["lead_id"]
    if (reference.scheme not in {"http", "https"} or not reference.hostname
            or reference.path.rstrip("/").rsplit("/", 1)[-1] not in {issue_id, approval.get("identifier")}
            or reference.fragment != f"comment-{parent_id}" or approval.get("parent_id", parent_id) != parent_id
            or lead_type not in {"agent", "member"}
            or not isinstance(instance, str) or not instance.strip()
            or not all(_canonical_uuid(value) for value in
                       (issue_id, workspace_id, project_id, parent_id, thread_id, lead_id))):
        raise DeliveryUnverified("approval, issue and parent scope disagree")

    comments = approval["comments"]
    parents = [comment for comment in comments if comment.get("id") == parent_id]
    if (len(parents) != 1 or parents[0].get("issue_id") != issue_id
            or parents[0].get("type") != "comment" or parents[0].get("deleted_at") is not None):
        raise DeliveryUnverified("original parent absent from complete thread")

    request_id, scope, reply_ref = (approval[field] for field in ("request_id", "scope", "reply_ref"))
    if not all(isinstance(value, str) and value.strip() for value in (request_id, scope, reply_ref)):
        raise DeliveryUnverified("approval evidence incomplete")
    known_id = approval.get("handoff_id")
    if known_id is not None and not _canonical_uuid(known_id):
        raise DeliveryUnverified("invalid known handoff ID")

    candidates = []
    for comment in comments:
        if comment.get("parent_id") != parent_id:
            continue
        header, separator, body = (comment.get("content") or "").partition("\n\n")
        match = _HEADER.fullmatch(header)
        if not match or not separator:
            continue
        handoff_id = match["handoff_id"]
        if handoff_id == known_id or _contains_reference(body, request_id):
            candidates.append((comment, match, body))

    if not candidates and known_id is None:
        return None
    if len(candidates) != 1:
        raise DeliveryUnverified("original delivery unavailable or ambiguous")
    comment, marker, body = candidates[0]
    handoff_id = marker["handoff_id"]
    if (not _canonical_uuid(handoff_id) or (known_id is not None and handoff_id != known_id)
            or (marker["target_type"], marker["target_id"]) != (lead_type, lead_id)
            or comment.get("issue_id") != issue_id or comment.get("author_type") != "member"
            or comment.get("type") != "comment" or comment.get("deleted_at") is not None
            or not all(_canonical_uuid(comment.get(key)) for key in ("id", "author_id"))
            or type(comment.get("revision")) is not int or comment["revision"] < 1
            or not _contains_reference(body, request_id) or not _decision_binding(body, approval)):
        raise DeliveryUnverified("original delivery differs from approved scope or current target")
    if approval.get("attested_at") is not None:
        try:
            confirmed = datetime.fromisoformat(approval["attested_at"])
            published = datetime.fromisoformat(comment["created_at"])
            if confirmed.tzinfo is None or published.tzinfo is None or published < confirmed:
                raise ValueError
        except (KeyError, TypeError, ValueError):
            raise DeliveryUnverified("delivery time does not follow attested approval") from None

    # The Backend fingerprints the inner args after resolving the instance and
    # removing request_id. This static helper never opens the writable journal.
    arguments = dict(workspace_id=workspace_id, project_id=project_id, issue_id=issue_id,
                     thread_id=thread_id, parent_id=parent_id, target_type=lead_type, target_id=lead_id,
                     content=body)
    db_uri = Path(state_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(db_uri, uri=True)) as db:
        rows = db.execute("""SELECT principal, fingerprint, result FROM native_operation_requests
                             WHERE request_id = ?""", (handoff_id,)).fetchall()

    matches = []
    for principal, fingerprint, raw_result in rows:
        key = str(uuid5(NAMESPACE_URL, f"multica-audit:{instance}:{workspace_id}:{principal}:{handoff_id}"))
        if not raw_result or marker["key"] != key:
            continue
        if approval.get("gateway_principal", principal) != principal:
            continue
        result = json.loads(raw_result)
        receipt = result.get("receipt")
        if result.get("status") != "confirmed" or not isinstance(receipt, dict):
            continue
        # The native thread reader resolves to the root. Some callers anchor
        # the same read at the direct parent instead, which also enters the hash.
        recorded_thread = receipt.get("thread_id")
        if recorded_thread not in (thread_id, parent_id):
            continue
        original_arguments = dict(arguments, thread_id=recorded_thread)
        if ActionJournal.fingerprint(instance, "reply_issue_thread", original_arguments) != fingerprint:
            continue
        expected = dict(thread_id=recorded_thread, parent_id=parent_id, comment_id=comment["id"],
                        author_id=comment["author_id"], author_type="member",
                        comment_revision=comment["revision"], target_type=lead_type, target_id=lead_id)
        if all(receipt.get(key) == value for key, value in expected.items()):
            matches.append(dict(**expected, handoff_id=handoff_id, principal=principal, content=body,
                                comment_url=approval["issue_ref"].partition("#")[0] + "#comment-" + comment["id"],
                                trigger_status=receipt.get("trigger_status")))
    if len(matches) != 1:
        raise DeliveryUnverified("Backend journal has no unique matching receipt")
    return matches[0]
