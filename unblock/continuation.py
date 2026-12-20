"""Evidence for a coordinator check. Never decide whether a reply grants permission."""

from datetime import timedelta
import re

from .native import _id, _time, NativeSourceError
from .pickup_signals import (
    ACTIVE, FAILED, _links, _mentions, _silent, _source_comment, _visible_body,
    _written_by_run,
)


_STOP = re.compile(r"暂停|暂缓|停止|停办|别再|无需跟进|不再(?:跟进|办理)|禁止接续|撤销|撤回|拒绝|不同意|"
                   r"不批准|等我|(?:仅|只)(?:归档|登记|回执|回件)|暂不推进|不用继续|不要继续|取消|先停|搁置|叫停|"
                   r"(?:勿|禁止|不要|不得|暂不)(?:启动|开工|执行|办理)|\b(?:stop|hold|pause)\b", re.I)
_PROTECTED = r"G8-REVIEW/1|t5-standard-|business\.approval-relay|^T5 受管|T5\s*受管单|只等\s*Worker"
_MANAGED = re.compile(r"AUTHZ-REQUEST/1|" + _PROTECTED, re.M | re.I)
# Historical discussion of a request format is not itself a native request.
_MANAGED_HISTORY = re.compile(r"^\s*AUTHZ-REQUEST/1\b|" + _PROTECTED, re.M | re.I)
_EXTERNAL = re.compile(r"等外部|等待外部|外部排期|已请示|已送签|待回复|等回件")
_RECHECK = re.compile(r"复查时间|(?:最迟|\d{1,2}[:：]\d\d|\d{4}-\d\d-\d\d).{0,24}(?:复查|回查|再查|核回)|"
                      r"(?:复查|回查|再查|核回).{0,16}\d{1,2}[:：]\d\d")
_PERMISSION = re.compile(r"授权|许可|批准|请示|审批")
_CARD_HOLD = re.compile(r"(?:本卡|全卡|整卡|整个任务|所有分支|全部)(?:均|请|先|立即|一律|都|[，： ]){0,3}(?:暂停|停止|暂缓|取消|搁置)|"
                        r"(?:暂停|停止|暂缓|取消|搁置)(?:本卡|全卡|整卡|整个任务|所有分支|全部)")


def eligible(card, lead):
    description = card.get("description") or ""
    return (card.get("status") == card.get("status_category") == "in_progress"
            and not _CARD_HOLD.search(description) and not _MANAGED.search(description)
            and card.get("assignee_type") == "agent" and card.get("assignee_id") == lead
            and card.get("blocked_count") == 0 and not card.get("stage")
            and not any(card.get(k) for k in ("archived_at", "deleted_at", "restricted", "duplicate_of"))
            and not (set(card.get("metadata") or {}) - {"review_submission"}))


def _asks(post, user):
    return any(f"(mention://member/{user})" in line for line in _visible_body(post))


def _hold(text):
    # Historical check instructions and quoted alternatives are not themselves
    # stop orders. Ambiguous current accounts remain with the daily reviewer.
    text = re.sub(r"(?:未见|核验|查验|检查|重验|时效、)撤销|同意或暂缓|"
                  r"(?:不要|不得|勿)[^，。；\n]{0,16}搁置", "", text)
    return bool(_STOP.search(text))


def _signal(kind, post, at):
    return dict(kind=kind, source_id=post["id"], source_run_id=post.get("source_task_id"),
                at=at.isoformat(), key="next:" + post["id"])


def failure(card, lead, runs, comments, items, since, now):
    """Reconcile a failed assignment, not free-form reports about other work."""
    worker = card.get("assignee_id")
    if not worker or worker == lead or not eligible(card, worker):
        return None
    pending = [i for i in items if i["status"] in {"待办", "待接", "在办"}
               and not i["unmet_dependencies"]]
    if not pending or any(_MANAGED.search(i["next"]) or _hold(i["next"]) for i in pending):
        return None
    task = max((r for r in runs if r["agent_id"] == worker), default=None,
               key=lambda r: _time(r["created_at"]))
    if (not task or task.get("kind") != "direct" or _links(task) != set()
            or task["status"] not in FAILED | {"completed"}):
        return None
    attribution = task.get("attribution") or {}
    evidence = attribution.get("evidence") or {}
    if (attribution.get("precise") is not True or evidence.get("kind") != "issue_assignment"
            or evidence.get("ref_id") != card["id"]):
        return None
    created, end = _time(task["created_at"]), _time(task["completed_at"])
    if not since <= created <= end <= now:
        return None
    if any(r is not task and (_time(r["created_at"]) >= created or _links(r) is None
                              or r["status"] in ACTIVE) for r in runs):
        return None
    # A direct assignment has no parent comment. Check the latest live
    # instruction on each side, without treating historical holds as current.
    for role in ("member", "lead"):
        prior = max((c for c in comments if not c.get("resolved_at") and not c.get("deleted_at")
                     and (c["author_type"] == "member" if role == "member" else c["author_id"] == lead)
                     and _time(c["created_at"]) < end and not _silent(c)),
                    key=lambda c: (_time(c["created_at"]), c["id"]), default=None)
        if prior and _hold(prior.get("content") or ""):
            return None
    # Any handoff, retry, acknowledgement or ambiguous later evidence takes priority.
    source = None
    for c in comments:
        text = c.get("content") or ""
        if (c.get("content_truncated") or c.get("thread_folded") or c.get("folded_count")
                or "parent_id" not in c or not c.get("deleted_at") and not c.get("resolved_at")
                and (_CARD_HOLD.search(text) or _MANAGED_HISTORY.search(text))):
            return None
        if c.get("source_task_id") == task["id"]:
            if (source or c["parent_id"] or _silent(c) or c.get("attachments")
                    or not _written_by_run(c, task, now) or _hold(text)
                    or "mention://" in text or _EXTERNAL.search(text) or _RECHECK.search(text)):
                return None
            source = c
        elif _time(c["created_at"]) >= created and (
                _time(c["created_at"]) >= end and not _silent(c)
                or not _source_comment(c) or _hold(text) or c.get("attachments") or _mentions(c)
                or _time(c["created_at"]) >= end and (_EXTERNAL.search(text) or _RECHECK.search(text))):
            return None
    if task["status"] == "completed":
        # A completed Run is insufficient. Require its own terminal workspace
        # failure report and a statement that execution did not take place.
        if not source or _time(source["created_at"]) != end:
            return None
        text = source["content"]
        if (not re.search(r"工作区.{0,30}(?:失败|阻塞|权限不足)|WRITE_OWNER", text)
                or not re.search(r"未(?:能)?(?:执行|运行|启动|开展|读取)", text)
                or re.search(r"已(?:经)?(?:完成|执行|恢复|成功|解决|交件|交付|提交|上传)|重试成功", text)):
            return None
    return dict(kind="execution_unconfirmed", source_id=source["id"] if source else None,
                source_run_id=task["id"], at=end.isoformat(), key="next:failure:" + task["id"])


def _unanswered(comments, lead, user):
    answered = {p["parent_id"] for p in comments if p["author_type"] == "member"
                and p["author_id"] == user and _source_comment(p) and not _silent(p)}
    return any(c["id"] not in answered and c["author_id"] == lead
               and _source_comment(c) and _asks(c, user) for c in comments)


def candidate(card, lead, user, runs, comments, items, since, now):
    """Use a fresh native exchange, not an idle duration, to identify a possible gap."""
    if not comments or not eligible(card, lead):
        return None
    pending = [i for i in items if i["status"] in {"等待", "待办", "待接", "在办"}
               and not i["unmet_dependencies"]]
    if not pending or any(_hold(i["next"]) or _MANAGED.search(i["next"]) for i in pending):
        return None
    posts = {c["id"]: c for c in comments}
    if any(c.get("content_truncated") or c.get("thread_folded") or c.get("folded_count")
           or "parent_id" not in c or c["parent_id"] and c["parent_id"] not in posts
           or (c.get("author_id") in (lead, user) and not c.get("deleted_at")
               and not c.get("resolved_at") and _CARD_HOLD.search(c.get("content") or ""))
           for c in comments):
        return None
    tasks = {r["id"]: r for r in runs}
    if any(_links(r) is None or r["status"] in ACTIVE for r in runs):
        return None
    # A routine note doesn't reset the handoff clock. A note carrying new
    # evidence, an explicit hold or an assignment may invalidate the gap.
    posts_by_time = sorted(comments, key=lambda c: (_time(c["created_at"]), c["id"]), reverse=True)
    for last in posts_by_time:
        if _MANAGED.search(last.get("content") or "") or _hold(last.get("content") or ""):
            return None
        if not _silent(last):
            break
        if (last.get("attachments") or not _source_comment(last) or _mentions(last)
                or _EXTERNAL.search(last["content"]) or _RECHECK.search(last["content"])
                or last.get("parent_id")):
            return None
    else:
        return None
    at = _time(last["created_at"])
    if not since <= at <= now or not _source_comment(last) or _silent(last):
        return None
    parent = posts.get(last["parent_id"])
    if (not parent or not _source_comment(parent) or _silent(parent)
            or _time(parent["created_at"]) > at):
        return None
    ancestor, visited = parent, set()
    while ancestor:
        if (ancestor["id"] in visited or not _source_comment(ancestor)
                or _MANAGED.search(ancestor["content"])
                or (ancestor is parent or ancestor["author_type"] == "member") and _hold(ancestor["content"])):
            return None
        visited.add(ancestor["id"])
        ancestor = posts.get(ancestor["parent_id"])

    def by_lead(post):
        task = tasks.get(post.get("source_task_id"))
        return (post["author_id"] == lead and task and task["status"] == "completed"
                and _written_by_run(post, task, now))

    def by_operator(post):
        return (post["author_type"] == "member" and post["author_id"] == user
                and not post.get("source_task_id"))

    # A direct reply without an observable handoff. Even a successful Run alone
    # doesn't prove the handoff. Never parse the reply as an approval.
    if by_operator(last) and by_lead(parent) and _asks(parent, user):
        if not re.fullmatch(r"(?:同意|批准|可以|按原范围推进|同意，按原范围推进)[。！! ]*",
                            last["content"].strip()):
            return None
        for r in runs:
            if last["id"] in _links(r):
                if r["agent_id"] != lead or r["status"] not in FAILED | {"completed"}:
                    return None
                at = max(at, _time(r["completed_at"]))
        return _signal("reply_unconfirmed", last, at)

    # An actual response from the assigned lead to a directed task. A mention,
    # an unresolved question, or an explicit wait is not a missing handoff.
    if (not by_lead(last) or not by_operator(parent) or _mentions(parent) != {lead}
            or _mentions(last) or _asks(last, user)
            or parent["id"] not in _links(tasks[last["source_task_id"]])):
        return None
    source = tasks[last["source_task_id"]]
    if any(c.get("source_task_id") == source["id"] and (_asks(c, user) or _mentions(c))
           for c in comments):
        return None
    if (_EXTERNAL.search(last["content"]) or any(_EXTERNAL.search(i["next"]) for i in pending)
            or _unanswered(comments, lead, user)):
        return None
    # Explicit evidence that work remains after a stage return. Only a human
    # or coordinator can establish whether the missing next step really is due.
    if _RECHECK.search(last["content"]) or any(_RECHECK.search(i["next"]) for i in pending):
        kind = "scheduled_only"
    elif any(i["status"] == "等待" and _PERMISSION.search(i["next"]) for i in pending):
        kind = "permission_path_unconfirmed"
    elif any(i["status"] in {"待办", "待接"} for i in pending):
        kind = "next_step_unconfirmed"
    else:
        return None
    return _signal(kind, last, _time(source["completed_at"]))


def scheduled(signal, rules, runs, lead, now, grace, outstanding):
    """Return (candidate, revisit time). Don't forget a future check on a quiet card."""
    tasks = {r["id"]: r for r in runs}
    deadline = None
    for rule in rules:
        if outstanding(rule):
            # Leave all existing wakeups and uncertain deliveries to their writer.
            due = _time(rule["next_fire_at"]) + grace if rule.get("next_fire_at") else None
            revisit = min(now + timedelta(minutes=15), due) if due and due > now else now + grace
            return None, revisit
        if (signal["source_id"] is None or rule.get("agent_id") != lead or rule.get("kind") != "at"
                or rule.get("mode") != "once" or not rule.get("fire_count")
                or rule.get("disabled_at") or rule.get("paused_reason")
                or rule.get("parent_comment_id") != signal["source_id"]):
            continue
        run = tasks.get(_id(rule["last_task_id"], "scheduled_run"))
        if not run or run["agent_id"] != lead:
            raise NativeSourceError("incomplete_wakeup_history")
        if run["status"] not in FAILED | {"completed"}:
            return None, None
        deadline = max(deadline or _time(signal["at"]), _time(run["completed_at"]))
    if deadline:
        signal = dict(signal, kind="due_unconfirmed", at=deadline.isoformat())
    elif signal["kind"] == "scheduled_only":
        return None, None
    return signal, None
