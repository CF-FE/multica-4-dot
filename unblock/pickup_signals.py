"""Find new evidence of a missed pickup on one native Issue."""

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import re
from uuid import UUID


ACTIVE = {"queued", "dispatched", "running", "deferred", "waiting_local_directory"}
FAILED = {"failed", "timed_out"}
TERMINAL = {"completed", "cancelled", "canceled", "stopped"} | FAILED
_RETURN = "continuation-return.v1"
_MENTION = re.compile(r"(?<!\\)\[@[^\]\n]+\]\(mention://agent/([a-f0-9-]{36})\)")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_INLINE = re.compile(r"(`+)(.*?)\1")
_LEGACY_RETURN = re.compile(
    r"(?:^|[。！；.!;]\s*)(?:请|供)(?:现任)?(?:项目)?负责人(?:本人)?(?:沿原号)?(?:核收|接回)")


def _uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def _instant(value):
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if instant.utcoffset() is not None:
            return instant
    except (AttributeError, TypeError, ValueError):
        pass
    return None


def _comment_body(row):
    body = row.get("content")
    return body.strip() if isinstance(body, str) else ""


def _silent(row):
    return _comment_body(row).split(maxsplit=1)[:1] == ["/note"]


def _visible_body(row):
    fence = None
    for line in _comment_body(row).splitlines():
        marker = _FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
        elif not line.lstrip().startswith(">"):
            yield _INLINE.sub("", line)


def _mentions(row):
    return {target for line in _visible_body(row) for target in _MENTION.findall(line) if _uuid(target)}


def _source_comment(row):
    return (row.get("type") == "comment" and not row.get("deleted_at") and not row.get("resolved_at")
            and row.get("revision") == 1 and _comment_body(row)
            and ("updated_at" not in row or _instant(row["updated_at"]) == _instant(row.get("created_at"))))


def _by_id(rows, issue, workspace=None):
    indexed = {}
    for row in rows:
        key = row.get("id")
        if (not _uuid(key) or key in indexed or row.get("issue_id") != issue
                or (workspace is not None and row.get("workspace_id") != workspace)):
            return None
        indexed[key] = row
    return indexed


def _links(run):
    links = {run.get("trigger_comment_id")} - {None}
    for field in ("delivered_comment_ids", "supplement_comment_ids"):
        value = run.get(field)
        if value is None:
            continue
        if not isinstance(value, list) or not all(_uuid(item) for item in value):
            return None
        links.update(value)
    return links if all(_uuid(ref) for ref in links) else None


def _written_by_run(comment, run, now):
    if (run is None or comment.get("author_type") != "agent" or comment.get("author_id") != run.get("agent_id")
            or comment.get("source_task_id") != run["id"] or not _source_comment(comment)):
        return False
    created = _instant(run.get("created_at"))
    started = _instant(run.get("started_at"))
    completed = _instant(run.get("completed_at"))
    posted = _instant(comment.get("created_at"))
    return (all(value is not None for value in (created, started, completed, posted))
            and created <= started <= posted <= completed <= now)


def _attachment(row):
    return any(_uuid(item.get("id")) and type(item.get("size_bytes")) is int and item["size_bytes"] > 0
               for item in row.get("attachments") or () if isinstance(item, dict))


def _branch(children, seeds):
    """Return distinct native descendants, even when the API repeats a parent."""
    pending = deque(seeds)
    seen = set()
    while pending:
        row = pending.popleft()
        if row["id"] not in seen:
            seen.add(row["id"])
            yield row
            pending.extend(children[row["id"]])


def _undirected_result(receipt, handoff, siblings, lead_run, now):
    silent = _silent(receipt)
    body = _comment_body(receipt)
    if silent:
        body = body.removeprefix("/note").lstrip()
    if body and body.splitlines()[0].strip() == _RETURN:
        return _attachment(receipt)
    if silent or not any(_LEGACY_RETURN.search(line.strip(" *")) for line in _visible_body(receipt)):
        return False
    # Original execution evidence can live on the adjacent lead post. Both the
    # actual handoff and the response must cite the same original on this card.
    return _attachment(receipt) or any(
        c["id"] != handoff["id"] and c["id"] in _comment_body(handoff) and c["id"] in body
        and _written_by_run(c, lead_run, now) and _attachment(c)
        and _instant(c["created_at"]) <= _instant(handoff["created_at"])
        for c in siblings)


def find_signal(card, lead_id, runs, comments, since, now, grace=180):
    """Return the newest proven pickup gap, with a stable key for the delegated Run.

    A typed return comes from the exact downstream Run of the current lead's
    ordinary, single-recipient instruction. An undirected result needs an
    attachment and an explicit return request. The signal asks a coordinator
    to reconcile available evidence and does not establish authorization or
    acceptance.
    """
    if (not _uuid(lead_id) or since.utcoffset() is None or now.utcoffset() is None or since > now
            or grace < 0 or card.get("status") in {"paused", "done", "closed", "cancelled", "canceled"}
            or card.get("status_category", card.get("status")) not in {"in_progress", "in_review"}):
        return None
    issue, workspace = card["id"], card["workspace_id"]
    tasks = _by_id(runs, issue, workspace)
    posts = _by_id(comments, issue)
    if tasks is None or posts is None:
        return None
    if any(r.get("status") not in TERMINAL or r.get("restricted", False) is not False
           or not _uuid(r.get("agent_id"))
           or r.get("project_id", card.get("project_id")) != card.get("project_id") for r in runs):
        return None

    children = defaultdict(list)
    for row in comments:
        if (row.get("content_truncated", False) is not False or row.get("folded_count", 0) != 0
                or "parent_id" not in row or (row["parent_id"] is not None and row["parent_id"] not in posts)):
            return None
        children[row.get("parent_id")].append(row)
    links = {r["id"]: _links(r) for r in runs}
    if any(refs is None for refs in links.values()):
        return None
    latest = None
    for worker in runs:
        reviewer = worker.get("agent_id")
        worker_created = _instant(worker.get("created_at"))
        worker_end = _instant(worker.get("completed_at"))
        if (reviewer == lead_id or worker["status"] != "completed" or worker_created is None
                or worker_end is None or worker_end > now):
            continue
        for handoff_id in links[worker["id"]]:
            handoff = posts.get(handoff_id)
            if (handoff is None or handoff.get("author_id") != lead_id or _silent(handoff)
                    or _mentions(handoff) != {reviewer}):
                continue
            lead_run = tasks.get(handoff.get("source_task_id"))
            if not _written_by_run(handoff, lead_run, now) or lead_run["status"] != "completed":
                continue
            handoff_at = _instant(handoff.get("created_at"))
            if handoff_at > worker_end:
                continue
            # A later attempt against this same work may already have replaced the result.
            if any(r["id"] != worker["id"] and r.get("agent_id") == reviewer and handoff_id in links[r["id"]]
                   and (_instant(r.get("created_at")) is None
                        or _instant(r.get("created_at")) >= worker_created)
                   for r in runs):
                continue

            receipts = [c for c in children[handoff_id] if _written_by_run(c, worker, now)
                        and _instant(c.get("created_at")) >= max(handoff_at, since)]
            if not receipts:
                continue
            related = list(_branch(children, children[handoff_id]))
            # Keep sibling work distinct through its current native handoff, and
            # be conservative if a participant already replied in this branch.
            first = min(_instant(c["created_at"]) for c in receipts)
            receipt_ids = {c["id"] for c in receipts}
            references = receipt_ids | {handoff_id}
            if any(c.get("author_type") == "agent" and c.get("author_id") == lead_id
                   and c.get("type") == "comment" and not c.get("deleted_at")
                   and (_instant(c.get("created_at")) or now) >= first
                   and any(ref in _comment_body(c) for ref in references) for c in comments):
                continue
            subsequent = [c for c in related if c["id"] not in receipt_ids
                          and c.get("type") == "comment" and not c.get("deleted_at")
                          and (_instant(c.get("created_at")) or now) >= first]
            if any(c.get("author_type") == "agent" and c.get("author_id") == lead_id for c in subsequent):
                continue
            directions = [c for c in receipts if not _silent(c) and _mentions(c) == {lead_id}]
            if len(directions) > 1 or any(_mentions(c) - {lead_id} for c in receipts):
                continue
            if not directions and any(not _silent(c) and lead_id in _mentions(c) for c in subsequent):
                continue
            # Another sender's later handoff or a genuine native delivery can
            # carry the result even when the result comment itself has no mention.
            related_ids = receipt_ids.copy()
            related_ids.update(c["id"] for c in subsequent if not _silent(c) and lead_id in _mentions(c))
            pickups = [r for r in runs if r["agent_id"] == lead_id and related_ids & links[r["id"]]]
            if any(r["status"] not in FAILED for r in pickups):
                continue
            finished = [_instant(r.get("completed_at")) for r in pickups]
            if any(t is None or t > now for t in finished):
                continue

            candidates = directions or [c for c in receipts if _undirected_result(
                c, handoff, children[handoff["parent_id"]], lead_run, now)]
            if len(candidates) != 1:
                continue
            receipt = candidates[0]
            ready_at = max(worker_end, _instant(receipt["created_at"]), *finished)
            if now - ready_at < timedelta(seconds=grace):
                continue
            signal = {
                "kind": "directed_pickup_missing" if directions else "return_handoff_missing",
                "source_id": receipt["id"], "source_run_id": worker["id"],
                "at": ready_at.astimezone(timezone.utc).isoformat(),
                "key": f"review-return:{handoff_id}:{worker['id']}",
            }
            rank = (ready_at, receipt["id"])
            if latest is None or rank > latest[0]:
                latest = (rank, signal)
    return latest[1] if latest else None
