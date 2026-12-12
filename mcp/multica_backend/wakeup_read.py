"""Read scoped v0.14.2 Issue Wakeups without returning their text bodies."""

from datetime import datetime, timezone
import json
import re

from .native_http import NativeHTTPError
from .native_operations import NativeOperationError, _array, _object, _revision, _scope, _uuid


WAKEUP_READ_TOOLS = frozenset({"list_issue_wakeups", "get_issue_wakeup", "list_issue_wakeup_runs"})
# The native ListWakeupRuns query returns the latest 10 direct Runs.
HISTORY_LIMIT = 10
_LABEL = re.compile(r"[a-z][a-z_0-9.]{0,63}")
_UNBLOCK_MARKER = re.compile(r"unblock\.v1:[a-f0-9]{64}")
_DOT_MARKER = re.compile(r"dot-wakeup\.v1:[a-f0-9]{64}")
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})")
_RULE_DATES = ("created_at", "updated_at", "next_fire_at", "expires_at", "disabled_at", "timed_out_at")
_RUN_DATES = ("created_at", "started_at", "completed_at")
_KINDS = {"at", "event", "every", "cron"}
_MODES = {"once", "continuous"}
_IN_FLIGHT = {"queued", "deferred", "dispatched", "running", "waiting_local_directory"}


def _boolean(row, field):
    value = row.get(field)
    if type(value) is not bool:
        raise NativeOperationError("native_schema_drift")
    return value


def _count(row, field, *, optional=False):
    value = row.get(field)
    if value is None and optional:
        return None
    if type(value) is not int or value < 0:
        raise NativeOperationError("native_schema_drift")
    return value


def _label(value):
    if not isinstance(value, str) or _LABEL.fullmatch(value) is None:
        raise NativeOperationError("native_schema_drift")
    return value


def _labels(value):
    return [_label(row) for row in _array(value)]


def _optional_id(value):
    return None if value is None else _uuid(value)


def _time(value, *, optional=False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or _TIMESTAMP.fullmatch(value) is None:
        raise NativeOperationError("native_schema_drift")
    try:
        utc = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise NativeOperationError("native_schema_drift") from None
    # Retain nanosecond precision when the source is already in UTC.
    if value.endswith("Z"):
        return value
    return utc.isoformat().replace("+00:00", "Z")


def _condition_type(row):
    condition = row.get("condition")
    if condition is None or condition == {}:
        return None
    return _label(_object(condition).get("type"))


def _recovery_hint(row, scope):
    """Recognize a scoped marker as a hint. The original ledger verifies its origin."""
    instruction = row.get("instruction")
    if not isinstance(instruction, str):
        return None
    header, separator, _ = instruction.partition("\n")
    if not separator or len(header) > 2048:
        return None
    if _DOT_MARKER.fullmatch(header):
        return {"kind": "cloud_followup", "marker": header, "verified": False}
    try:
        fields = json.loads(header)
    except (ValueError, RecursionError):
        return None
    if not isinstance(fields, dict):
        return None
    common = {
        **scope,
        "thread_id": row.get("parent_comment_id"),
        "coordinator_id": row["agent_id"],
        "issuer": row.get("created_by"),
    }
    if (None in common.values() or any(fields.get(k) != v for k, v in common.items())
            or row.get("created_by_agent") is not False or row.get("source_task_id") is not None
            or row["kind"] != "event" or row["mode"] != "once" or row.get("expiry_seconds") != 60
            or row.get("on_timeout") != "end" or _condition_type(row) != "issue_field"):
        return None
    marker = fields.get("marker")
    if not isinstance(marker, str) or _UNBLOCK_MARKER.fullmatch(marker) is None:
        return None
    kind = fields.get("type")
    if kind == "pickup-review.v1":
        return {"kind": "workspace_pickup", "marker": marker, "verified": False}
    if kind == "coordinator-checkpoint-review" and fields.get("source") == "registered-issue-thread":
        return {"kind": "registered_checkpoint", "marker": marker, "verified": False}
    return None


def _rule(row, scope):
    enabled = _boolean(row, "enabled")
    kind, mode = _label(row.get("kind")), _label(row.get("mode"))
    if kind not in _KINDS or mode not in _MODES:
        raise NativeOperationError("native_schema_drift")
    paused = row.get("paused_reason")
    if paused is not None and not isinstance(paused, str):
        raise NativeOperationError("native_schema_drift")
    status = row.get("last_task_status")
    fire_count = _count(row, "fire_count")
    last_run = _optional_id(row.get("last_task_id"))
    return {
        "wakeup_id": _uuid(row.get("id")),
        "agent_id": _uuid(row.get("agent_id")),
        "parent_comment_id": _optional_id(row.get("parent_comment_id")),
        "kind": kind,
        "mode": mode,
        "status": "enabled" if enabled else "paused" if paused else "inactive",
        "enabled": enabled,
        "pause_reason": paused if paused in {"loop", "rate", "max_fires"} else "other" if paused else None,
        "has_error": bool(row.get("last_error")),
        "revision": _revision(row),
        "fire_count": fire_count,
        "max_fires": _count(row, "max_fires", optional=True),
        "interval_seconds": _count(row, "interval_seconds", optional=True),
        "event_types": _labels(row.get("event_types")),
        "condition_type": _condition_type(row),
        "last_run_id": last_run,
        "last_run_status": None if status is None else _label(status),
        "last_run_in_flight": status in _IN_FLIGHT if isinstance(status, str) else False,
        "pending_possible": (
            kind == "event" and mode == "once" and not enabled and fire_count == 0 and last_run is None
            and not (row.get("disabled_at") or row.get("timed_out_at") or paused)
        ),
        **{key: _time(row.get(key), optional=key not in {"created_at", "updated_at"}) for key in _RULE_DATES},
        "recovery_hint": _recovery_hint(row, scope),
    }


def _run(row, scope, wakeup_id):
    # The native history query already binds Issue and Wakeup. Reject any
    # contradictory scope fields if the response contract starts returning them.
    expected = {**scope, "wakeup_id": wakeup_id}
    _scope(row, **{key: value for key, value in expected.items() if key in row and key != "instance_id"})
    return {
        "run_id": _uuid(row.get("id")),
        "status": _label(row.get("status")),
        "triggers": _labels(row.get("triggers")),
        "commented": _boolean(row, "commented"),
        **{key: _time(row.get(key), optional=key != "created_at") for key in _RUN_DATES},
    }


def read_wakeup(ops, name, args):
    """Verify scope and native visibility before returning an Issue Wakeup projection."""
    if name not in WAKEUP_READ_TOOLS:
        raise NativeOperationError("unknown_action")
    fetch_one = name != "list_issue_wakeups"
    fields = {"workspace_id", "project_id", "issue_id"}
    if fetch_one:
        fields.add("wakeup_id")
    if not isinstance(args, dict) or args.keys() != fields:
        raise NativeOperationError("invalid_arguments")
    ids = {key: _uuid(value, "invalid_arguments") for key, value in args.items()}
    ws, project, issue = (ids[key] for key in ("workspace_id", "project_id", "issue_id"))
    ops.verify_issue_access(ws, project, issue)
    scope = {"instance_id": ops._instance_id, "workspace_id": ws, "project_id": project, "issue_id": issue}
    path = f"/api/issues/{issue}/wakeups"
    ordered = {}
    for untrusted in _array(ops._get(path, ws)):
        row = _object(untrusted)
        _scope(row, workspace_id=ws, issue_id=issue)
        if "project_id" in row:
            _scope(row, project_id=project)
        key = _uuid(row.get("id"))
        if key in ordered:
            raise NativeOperationError("native_schema_drift")
        ordered[key] = row

    if fetch_one:
        selected = ordered.get(ids["wakeup_id"])
        if selected is None:
            raise NativeOperationError("wakeup_not_found")
        candidates = [selected]
    else:
        candidates = ordered.values()

    # v0.14.2's native Issue list has no target visibility predicate. Apply
    # native GetAgent's access check for each distinct Wakeup recipient.
    visible = {}

    def agent_visible(agent_id):
        if agent_id not in visible:
            try:
                agent = _object(ops._get(f"/api/agents/{agent_id}", ws))
                _scope(agent, id=agent_id, workspace_id=ws)
            except NativeHTTPError as exc:
                if exc.http_status not in (403, 404):
                    raise
                visible[agent_id] = False
            else:
                visible[agent_id] = True
        return visible[agent_id]

    rules = []
    complete = True
    for row in candidates:
        agent_id = _uuid(row.get("agent_id"))
        if agent_visible(agent_id):
            rules.append(_rule(row, scope))
        else:
            complete = False

    if fetch_one and not rules:
        raise NativeOperationError("wakeup_not_found")

    wakeup_id = ids.get("wakeup_id")
    runs = []
    if name == "list_issue_wakeup_runs":
        rows = _array(ops._get(f"{path}/{wakeup_id}/runs", ws))
        if len(rows) > HISTORY_LIMIT:
            raise NativeOperationError("native_schema_drift")
        runs = [_run(_object(row), scope, wakeup_id) for row in rows]
    run_ids = {row["run_id"] for row in runs}
    if len(run_ids) != len(runs):
        raise NativeOperationError("native_schema_drift")
    run_ids.update(rule["last_run_id"] for rule in rules if rule["last_run_id"] is not None)

    # A rule can change recipient when edited. Check the actual historical
    # recipient for direct Runs and last-run references in one Issue timeline.
    readback = {}
    if run_ids:
        timeline = _array(ops._get(f"/api/issues/{issue}/task-runs?scope=issue&view=timeline", ws))
        for value in timeline:
            native = _object(value)
            run_id = native.get("id")
            if not isinstance(run_id, str) or run_id not in run_ids:
                continue
            if run_id in readback:
                raise NativeOperationError("native_schema_drift")
            _scope(native, issue_id=issue, workspace_id=ws)
            if "project_id" in native:
                _scope(native, project_id=project)
            recipient = None
            if native.get("restricted", False) is False:
                agent_id = _uuid(native.get("agent_id"))
                if agent_visible(agent_id):
                    recipient = agent_id
            readback[run_id] = recipient

    for rule in rules:
        last_run_id = rule["last_run_id"]
        rule["last_run_unavailable"] = last_run_id is not None and not readback.get(last_run_id)
        if rule["last_run_unavailable"]:
            rule["last_run_id"] = rule["last_run_status"] = None
            complete = False

    ops._issue(ws, project, issue)
    if not fetch_one:
        return {**scope, "wakeups": rules, "complete": complete}
    if name == "get_issue_wakeup":
        return {**scope, "wakeup": rules[0]}

    visible_runs = [{**row, "agent_id": readback[row["run_id"]]} for row in runs if readback.get(row["run_id"])]
    return {
        **scope,
        "wakeup_id": wakeup_id,
        "runs": visible_runs,
        "complete": complete and len(visible_runs) == len(runs),
        "history_limit": HISTORY_LIMIT,
        "older_runs_may_exist": len(runs) == HISTORY_LIMIT,
        "last_run_id": rules[0]["last_run_id"],
        "last_run_unavailable": rules[0]["last_run_unavailable"],
    }
