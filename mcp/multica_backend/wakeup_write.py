"""Cloud-owned review wakeups. The native timer and the cloud share Tencent admission."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
import os
import re
import subprocess
from uuid import UUID

from .native_http import NativeHTTPError
from .native_operations import NativeOperationError, _array, _scope, _uuid
from .wakeup_plan import build_plan, WakeupPlanError

WRITE = {"create_issue_wakeup", "update_issue_wakeup", "disable_issue_wakeup", "trigger_issue_wakeup"}
FOCUS = {"delivery": "核实已交付实物和原验收回执", "handoff": "核实原回件是否已具名接手",
         "dependency": "核实原等待条件和依赖是否已解除"}
ACTIVE = {"queued", "dispatched", "waiting_local_directory", "running", "deferred"}
PREFIX = "dot-wakeup.v1:"


def require(value, code):
    if not value:
        raise NativeOperationError(code)


def digest(*parts):
    return sha256(json.dumps(parts, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def reserve(ops, args, action, token):
    """Only fixed identifiers reach a forced command. Never forward credentials or user text."""
    config = os.getenv("MULTICA_WAKE_GATE")
    require(ops._instance_id == "tencent" and config and os.path.isabs(config), "wakeup_gate_unavailable")
    require(action in {"claim", "complete", "abort", "status"} and re.fullmatch("[0-9a-f]{64}", token),
            "invalid_gate_operation")
    ids = [str(UUID(args[k])) for k in ("workspace_id", "project_id", "issue_id")]
    try:
        call = subprocess.run(["/usr/bin/ssh", "-F", config, "-T", "-oBatchMode=yes",
                               "-oStrictHostKeyChecking=yes", "multica-wakeup-gate",
                               "wake-gate-v1", action, *ids, token], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=12, check=True, env={"PATH": "/usr/bin:/bin"})
        answer = call.stdout.decode("ascii").strip()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise NativeOperationError("wakeup_gate_unavailable") from None
    require(answer in {"won", "pending", "done", "busy", "released", "absent"}, "wakeup_gate_unavailable")
    return answer


def rules(ops, ws, issue):
    rows = _array(ops._get(f"/api/issues/{issue}/wakeups", ws))
    for row in rows:
        _scope(row, workspace_id=ws, issue_id=issue)
        _uuid(row.get("id"))
        require(type(row.get("enabled")) is bool and isinstance(row.get("instruction"), str),
                "wakeup_unconfirmed")
    require(len({r["id"] for r in rows}) == len(rows), "wakeup_unconfirmed")
    return rows


def pending(rule):
    return (rule["enabled"] or rule.get("last_task_status") in ACTIVE or
            (rule.get("kind") == "event" and rule.get("mode") == "once" and
             not any(rule.get(k) for k in ("disabled_at", "last_task_id", "fire_count",
                                          "timed_out_at", "paused_reason"))))


def dispatch_with_gate(ops, principal, action, args):
    """Serialize ordinary Run creation with recovery. T5 has its own fenced route."""
    request = _uuid(args["request_id"])
    native = {k: _uuid(v) if k.endswith("_id") and v is not None else v
              for k, v in args.items() if k != "request_id"}
    if action == "rerun_run":
        native.setdefault("fresh", False)
    fp = ops._journal.fingerprint(ops._instance_id, action, native)
    token = digest(principal, request, fp)
    ws, issue = native["workspace_id"], native["issue_id"]
    ops.verify_issue_access(ws, native["project_id"], issue)
    previous = ops._journal.get(principal, request, fp)
    if previous is not None:
        # Existing operations reconcile the original receipt without another POST.
        result = ops.call(principal, action, args)
        if result["status"] == "confirmed":
            reserve(ops, native, "complete", token)
        return result
    decision = reserve(ops, native, "claim", token)
    require(decision == "won", "wakeup_gate_" + decision)
    try:
        rows = rules(ops, ws, issue)
        parent = native.get("parent_id")
        target = native.get("target_id") or native.get("assignee_id")
        # An unrelated specialist's own timer must not freeze all work on
        # the card. Both managed recovery paths target the coordinator.
        require(not any(pending(r) and (not target or r.get("agent_id") in {ops._coordinators[ws], target}
                        or (parent and r.get("parent_comment_id") == parent)) for r in rows),
                "wakeup_already_pending")
        require(not any(parent and r.get("parent_comment_id") == parent and
                        (r.get("last_task_id") or r.get("fire_count")) for r in rows),
                "checkpoint_already_covered")
        runs = timeline(ops, ws, issue)
        require(not any(r["status"] in ACTIVE and
                        (not target or r.get("agent_id") in {target, ops._coordinators[ws]}
                         or r.get("trigger_evidence_kind") == "issue_wakeup") for r in runs),
                "issue_run_in_flight")
        result = ops.call(principal, action, args)
    except Exception:
        # NativeOperations claims durably before its only write. An existing
        # claim (including a competing one) must never be released on error.
        if ops._journal.get(principal, request, fp) is None:
            reserve(ops, native, "abort", token)
        raise
    if result["status"] in {"confirmed", "rejected"}:
        reserve(ops, native, "complete", token)
    return result


def timeline(ops, ws, issue):
    rows = _array(ops._http.request("GET", f"/api/issues/{issue}/task-runs?scope=issue&view=timeline",
                                    workspace_id=ws, incomplete_headers=("X-Active-Runs-Truncated",)))
    for r in rows:
        _scope(r, workspace_id=ws, issue_id=issue)
        require(not r.get("restricted") and r.get("status") in ACTIVE | {
            "completed", "failed", "cancelled", "canceled", "stopped", "timed_out"}, "run_unconfirmed")
    return rows


def marker(ops, principal, a):
    return PREFIX + digest(ops._instance_id, principal, a["workspace_id"], a["project_id"],
                           a["issue_id"], a["parent_id"])


def instruction(key, focus):
    return key + "\n" + FOCUS[focus] + "。仅在原卡核账，先核当前项目、现任、暂停与在途。已有办理或权限不明即停，不重复派工、不执行生产、不代签、不续额。按原回程反馈。"


def owned(ops, rule, key, target):
    return (rule.get("created_by") == ops._expected_user_id and rule.get("created_by_agent") is False
            and rule.get("source_task_id") is None and rule.get("agent_id") == target
            and rule["instruction"] in {instruction(key, f) for f in FOCUS})


def prepare(ops, principal, action, a, allowed, now):
    ws, project, issue = (a[k] for k in ("workspace_id", "project_id", "issue_id"))
    target = ops._coordinators[ws]
    site = ops._delegated_project(ws, project)
    card = ops._issue(ws, project, issue)
    stop = action == "disable_issue_wakeup"
    if not stop:
        require(site.get("visibility") == "workspace" and not site.get("archived_at")
                and site.get("status") not in {"paused", "archived", "closed", "cancelled", "done", "completed"}
                and card.get("status_category") in {"todo", "in_progress", "in_review"}
                and not card.get("blocked_count") and not card.get("duplicate_of"),
                "inactive_or_blocked_issue")
        ops._agent(ws, target)
    path = f"/api/issues/{issue}/wakeups"
    rows = rules(ops, ws, issue)
    rule = None
    if action == "create_issue_wakeup":
        parent = a["parent_id"]
    else:
        found = [r for r in rows if r["id"] == a["wakeup_id"]]
        require(len(found) == 1, "wakeup_not_found")
        rule = found[0]
        parent = _uuid(rule.get("parent_comment_id"))
        require(rule.get("revision") == a["expected_revision"], "wakeup_revision_changed")
        require(rule.get("enabled") and not rule.get("disabled_at"), "wakeup_not_armed")
    key = marker(ops, principal, dict(a, parent_id=parent))
    if rule:
        require(owned(ops, rule, key, target), "wakeup_not_cloud_owned")
        path += "/" + rule["id"]
        if stop:
            return "POST", path + "/disable", None, rule["instruction"]
    thread = ops._read_thread(ws, issue, parent)
    require(any(c["id"] == parent and c["type"] == "comment" and c["deleted_at"] is None
                and not c.get("resolved_at") for c in thread), "thread_parent_unconfirmed")
    require(not any(pending(r) for r in rows if r is not rule), "wakeup_already_pending")
    runs = timeline(ops, ws, issue)
    if action == "create_issue_wakeup":
        require(not any(r.get("parent_comment_id") == parent and
                        (r["instruction"].startswith(key + "\n") or r.get("fire_count") or
                         r.get("last_task_id")) for r in rows), "checkpoint_already_covered")
        try:
            plan = build_plan(a["plan"], now)
        except WakeupPlanError:
            raise NativeOperationError("invalid_wakeup_plan") from None
        if plan["kind"] == "every":
            require(project in allowed, "periodic_wakeup_not_authorized")
        source = plan.get("filter_task_id")
        if source:
            require(any(r["id"] == source and r["status"] in ACTIVE and r["agent_id"] != target
                        and (r.get("trigger_comment_id") == parent or parent in
                             (r.get("delivered_comment_ids") or [])) for r in runs), "source_run_unconfirmed")
        require(not any(r["status"] in ACTIVE and r["id"] != source for r in runs), "issue_run_in_flight")
        require(not any(r.get("agent_id") == target and (r.get("trigger_comment_id") == parent or
                        parent in (r.get("delivered_comment_ids") or []) or
                        parent in (r.get("supplement_comment_ids") or []))
                        for r in runs), "checkpoint_already_covered")
        text = instruction(key, a["focus"])
        return "POST", path, dict(plan, agent_id=target, parent_comment_id=parent, instruction=text), text
    require(not any(r["status"] in ACTIVE for r in runs), "issue_run_in_flight")
    if action == "update_issue_wakeup":
        text = instruction(key, a["focus"])
        require(text != rule["instruction"], "wakeup_unchanged")
        return "PATCH", path + "/instruction", dict(expected_instruction=rule["instruction"],
                revision=rule["revision"], instruction=text), text
    require(rule.get("mode") == "once" and rule.get("kind") == "at" and rule.get("fire_count") == 0
            and not rule.get("last_task_id") and rule.get("next_fire_at") and
            datetime.fromisoformat(rule["next_fire_at"]) > now + timedelta(minutes=3),
            "unsafe_manual_wakeup")
    return "POST", path + "/trigger", None, rule["instruction"]


def matches_plan(row, plan):
    if row.get("revision") != 1:
        return False
    if plan["kind"] == "at":
        if (row.get("kind"), row.get("mode")) != ("at", "once"):
            return False
        due = row.get("next_fire_at")
        if not due:
            return bool(row.get("last_task_id"))
        return datetime.fromisoformat(due) == datetime.fromisoformat(plan["at"])
    frozen = build_plan(plan, datetime.now(timezone.utc))
    for field, value in frozen.items():
        saved = row.get("expiry_seconds" if field == "expires_in_seconds" else field)
        if field == "event_types":
            saved = sorted(saved or [])
        if saved != value:
            return False
    return True


def proof(ops, a, action, expected):
    ws, issue = a["workspace_id"], a["issue_id"]
    rows = rules(ops, ws, issue)
    found = [r for r in rows if r["instruction"] == expected
             and ("wakeup_id" not in a or r["id"] == a["wakeup_id"])
             and ("parent_id" not in a or r.get("parent_comment_id") == a["parent_id"])
             and owned(ops, r, expected.splitlines()[0], ops._coordinators[ws])]
    if len(found) != 1:
        return None
    row = found[0]
    if action == "create_issue_wakeup" and not matches_plan(row, a["plan"]):
        return None
    if action == "disable_issue_wakeup" and (row["enabled"] or not row.get("disabled_at")):
        return None
    if action == "trigger_issue_wakeup" and not row.get("last_task_id"):
        return None
    return {"wakeup_id": row["id"], "revision": row["revision"], "enabled": row["enabled"],
            "last_run_id": row.get("last_task_id"), "fire_count": row.get("fire_count"),
            "next_fire_at": row.get("next_fire_at")}


def write_wakeup(ops, principal, action, args, allowed=frozenset()):
    a = {k: str(UUID(v)) if k.endswith("_id") else v for k, v in args.items()}
    ws, project, issue = (a[k] for k in ("workspace_id", "project_id", "issue_id"))
    ops.verify_issue_access(ws, project, issue)
    request = a.pop("request_id")
    journal = ops._journal
    fp = journal.fingerprint(ops._instance_id, action, a)
    token = digest(principal, request, fp)
    prior = journal.get(principal, request, fp)
    base = dict(instance_id=ops._instance_id, workspace_id=ws, project_id=project, issue_id=issue,
                request_id=request, action=action)
    if prior and prior["status"] != "unknown":
        reserve(ops, a, "complete", token)
        return {**base, **prior}
    if not prior:
        decision = reserve(ops, a, "claim", token)
        require(decision == "won", "wakeup_gate_" + decision)
        try:
            method, path, body, expected = prepare(ops, principal, action, a, allowed, datetime.now(timezone.utc))
            previous = journal.claim(principal, request, fp)
            require(previous is None, "wakeup_reconcile_required")
        except Exception:
            reserve(ops, a, "abort", token)
            raise
        try:
            ops._http.request(method, path, body=body, workspace_id=ws)
        except NativeHTTPError as exc:
            if exc.http_status in {400, 401, 403, 404, 409, 422}:
                result = {"status": "rejected", "reason": exc.code}
                journal.finish(principal, request, fp, result)
                reserve(ops, a, "complete", token)
                return {**base, **result}
    else:
        if action == "create_issue_wakeup":
            expected = instruction(marker(ops, principal, a), a["focus"])
        else:
            matches = [r for r in rules(ops, ws, issue) if r["id"] == a["wakeup_id"]]
            require(len(matches) == 1, "wakeup_not_found")
            key = marker(ops, principal, dict(a, parent_id=matches[0]["parent_comment_id"]))
            expected = instruction(key, a["focus"]) if "focus" in a else matches[0]["instruction"]
            require(owned(ops, matches[0], key, ops._coordinators[ws]), "wakeup_not_cloud_owned")
    try:
        receipt = proof(ops, a, action, expected)
    except (NativeHTTPError, NativeOperationError):
        receipt = None
    if not receipt:
        return {**base, "status": "unknown", "reason": "wakeup_reconcile_required"}
    saved = journal.confirm(principal, request, fp, {"status": "confirmed", "receipt": receipt})
    reserve(ops, a, "complete", token)
    return {**base, **saved}
