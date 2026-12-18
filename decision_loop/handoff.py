"""Native-only lead review and return. Never execute a writer or touch Mailbox."""
import re
from .runtime import native_note
from .receipt import NativeReceiptError, _uuid
from .checkpoint import canonical

RESULT = "writer-result"
REVIEW = "lead-review"
RETURN = "lead-return"


def check_route(rt, parent, anchors=()):
    ctx = rt.context
    if rt.native.bind(rt.checkpoint) != ctx or ctx.parent_id not in (parent, *anchors):
        raise NativeReceiptError("original lead Run and return thread required")
    if parent is not None:
        rows = [r for r in rt.native.comments(ctx) if r.get("id") == parent]
        if (len(rows) != 1 or rows[0].get("issue_id") != ctx.issue_id
                or rows[0].get("deleted_at") or rows[0].get("revision") != 1):
            raise NativeReceiptError("original request missing or revised")


def _note(rt, kind, execution, data, parent, anchors=()):
    check_route(rt, parent, anchors)
    cp = rt.checkpoint
    before = cp.entry(kind, execution)
    receipt = native_note(rt, kind, execution, data)
    if receipt["status"] != "posted":
        return None
    old = before and before["receipt"]
    if old and old.get("comment_id") != receipt["comment_id"]:
        raise NativeReceiptError("different prior receipt")
    matches = [r for r in rt.native.comments(rt.context) if r.get("id") == receipt["comment_id"]]
    if len(matches) != 1:
        raise NativeReceiptError("missing readback")
    row = matches[0]
    if (row.get("parent_id") not in (parent, *anchors) or row.get("revision") != 1 or row.get("deleted_at")
            or row.get("author_id") != rt.context.agent_id or row.get("author_type") != "agent"
            or row.get("issue_id") != rt.context.issue_id or row.get("source_task_id") != receipt["source_run_id"]
            or row.get("content") != "/note " + kind + " " + canonical(data)):
        raise NativeReceiptError("native receipt changed")
    return receipt["comment_id"]


def handoff(rt, result, *, review=None):
    """Called by trusted writers after verifying actual effects. Not an input parser."""
    if (not isinstance(result, dict) or set(result) != {"action","execution","scope","candidate","status","proof"}
            or not all(isinstance(v,str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,160}", v) for v in result.values())
            or not _uuid(result["execution"]) or not re.fullmatch("[0-9a-f]{64}", result["proof"])
            or result["status"] not in ("registered","completed")):
        raise ValueError("verified business outcome required")
    cp, execution = rt.checkpoint, result["execution"]
    check_route(rt, rt.context.parent_id)
    previous = cp.entry(RESULT, execution)
    request = previous["input"]["request"] if previous else rt.context.parent_id
    cp.freeze(RESULT, execution, dict(result, request=request))
    return recover(rt, execution, review=review)


def recover(rt, execution, *, review=None):
    """Replay only the delivery stages. Pending claims never send a second time."""
    cp = rt.checkpoint
    frozen = cp.entry(RESULT, execution)
    if not frozen or frozen["input"]["execution"] != execution:
        raise ValueError("no original verified writer result")
    data = frozen["input"]
    parent = data["request"]
    progress = dict(status="pending", execution=execution)
    # Comment-triggered Runs can only post under their own native trigger.
    # A later Run may resume under a verified note in this exact chain.
    anchors = []
    for kind in (RESULT, REVIEW):
        saved = cp.load(kind, execution)
        if saved and _uuid(saved.get("comment_id")):
            anchors.append(saved["comment_id"])
    previous = cp.entry("qualification-return",execution) if data["action"] == "qualification.register" else None
    if previous:
        if any(previous["input"].get(k)!=data[k] for k in ("action","scope","execution","candidate","status")):
            raise NativeReceiptError("prior registration receipt conflict")
        note_id = _note(rt, "qualification-return", execution, previous["input"], parent, anchors)
    else:
        note_id = _note(rt, RESULT, execution, data, parent, anchors)
    if not note_id:
        return progress
    progress["result_id"] = note_id
    if rt.context.parent_id not in (parent, note_id) and not cp.load(REVIEW, execution):
        raise NativeReceiptError("unverified review trigger")
    prior = cp.entry(REVIEW, execution)
    if review is None:
        # A frozen draft alone does not prove the lead sent an acceptance.
        if not prior or not prior["claimed"]:
            return dict(progress, status="awaiting_review")
        review = prior["input"]
    if (not isinstance(review, dict) or set(review) != {"execution","result_id","scope","conclusion","missing","next"}
            or review["execution"] != execution or review["result_id"] != note_id or review["scope"] != data["scope"]
            or not all(isinstance(v,str) and 0 < len(v.strip()) <= 512 and "\0" not in v
                       and "mention://" not in v.lower() for v in review.values())):
        raise ValueError("explicit scoped lead verdict required")
    review_id = _note(rt, REVIEW, execution, review, parent, anchors)
    if not review_id:
        return progress
    progress["review_id"] = review_id
    final = dict(review, review_id=review_id, action=data["action"], status=data["status"])
    final_id = _note(rt, RETURN, execution, final, parent, (note_id,review_id))
    if not final_id:
        return progress
    return dict(progress, status="returned", comment_id=final_id)
