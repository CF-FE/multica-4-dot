"""One admission and submission path. The original execution ledgers own all effects."""
from dataclasses import dataclass
from typing import Protocol
import subprocess


class Conflict(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Conflict(message)


@dataclass(frozen=True)
class Permit:
    source: str
    proof: object
    limit: int
    payload: object


@dataclass(frozen=True)
class Hold:
    result: dict


class Adapter(Protocol):
    source: str

    def lookup(self) -> dict | None: ...
    def authorize(self) -> Permit | Hold: ...
    def reserve(self, permit: Permit) -> object: ...
    def submit(self, intent: object) -> object: ...
    def receipt(self, intent: object, response: object, error: Exception | None) -> dict: ...


def dispatch_once(adapter: Adapter):
    """Only a provably unsent source may enter authorize. Never retry a send here."""
    prior = adapter.lookup()
    if prior is not None:
        return prior
    permit = adapter.authorize()
    if isinstance(permit, Hold):
        return permit.result
    require(isinstance(permit, Permit) and permit.source and permit.source == adapter.source
            and permit.proof, "missing or foreign execution permit")
    require(type(permit.limit) is int and permit.limit > 0, "quota exhausted")
    # The adapter commits its original marker/CAS before any uncertain I/O.
    intent = adapter.reserve(permit)
    if isinstance(intent, Hold):
        return intent.result
    require(intent, "missing dispatch intent")
    try:
        response = adapter.submit(intent)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        return adapter.receipt(intent, None, error)
    return adapter.receipt(intent, response, None)


def current_failure(record, reference, source):
    return (record["current"] is True and record["reference"] == reference
            and reference["registration_id"] == source
            and record["observation"]["outcome"] == "not_met")


def successor_id(db, source):
    rows = db.execute("""SELECT id FROM fanren_outcome_units
        WHERE json_extract(snapshot,'$.prior_registration_id')=? LIMIT 2""", (source,)).fetchall()
    require(len(rows) <= 1, "ambiguous successor: reconcile the original unit")
    return rows[0][0] if rows else None


def original_parent(host):
    issue = host.native("issue", "get", host.issue)
    require(issue["project_id"] == host.site.project_id and not issue.get("archived_at")
            and issue["status"] not in ("done", "cancelled", "canceled")
            and issue.get("status_category") != "closed", "inactive or moved card")
    runs = host.native("issue", "runs", host.issue, "--active")
    current = next((r for r in runs if r["id"] == host.run), None)
    require(current and (current["agent_id"], current["issue_id"], current["status"]) ==
            (host.agent, host.issue, "running"), "original active Run required")
    parent = current.get("trigger_comment_id") or host.site.origin.parent_comment_id
    row = host.thread.comments.get(parent)
    require(row and host.thread.in_scope(row), "Run trigger outside original thread")
    return parent
