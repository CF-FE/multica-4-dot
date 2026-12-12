"""Validate the bounded subset of native Multica Issue Wakeup plans."""

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
import re
from uuid import UUID


_YEAR_SECONDS = 31_536_000
_DEFAULT_EVENT_WAIT_SECONDS = 86_400
_TERMINAL_EVENTS = frozenset(("task.completed", "task.failed", "task.cancelled"))
_TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                   r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])")
_FIELDS = {
    "at": frozenset(("kind", "at")),
    "task_terminal": frozenset(("kind", "task_id", "events", "expires_in_seconds")),
    "every": frozenset(("kind", "interval_seconds", "max_fires")),
}


class WakeupPlanError(ValueError):
    """The supplied plan is outside the supported wakeup policy."""


def _as_int(value, minimum, maximum, field):
    if type(value) is not int or not minimum <= value <= maximum:
        raise WakeupPlanError(f"invalid {field}")
    return value


def _as_time(value):
    if not isinstance(value, str) or not _TIME.fullmatch(value):
        raise WakeupPlanError("at must be an RFC3339 timestamp with an explicit offset")
    try:
        return datetime.fromisoformat(value).astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise WakeupPlanError("invalid at timestamp") from exc


def _as_id(value):
    if isinstance(value, str):
        try:
            normalized = str(UUID(value))
            if normalized == value.lower():
                return normalized
        except ValueError:
            pass
    raise WakeupPlanError("invalid task_id")


def build_plan(args: Mapping, now: datetime) -> dict:
    """Return the native create body fields owned by a managed plan.

    Caller must verify Issue, thread, destination and any source Run. Normalized
    timestamps and events let the caller bind an immutable request before a write.
    """
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise WakeupPlanError("now must be timezone-aware")
    if not isinstance(args, Mapping):
        raise WakeupPlanError("plan must be an object")
    kind = args.get("kind")
    if not isinstance(kind, str) or kind not in _FIELDS or set(args) - _FIELDS[kind]:
        raise WakeupPlanError("unsupported or inconsistent plan fields")

    if kind == "at":
        at = _as_time(args.get("at"))
        if not timedelta(0) < at - now <= timedelta(seconds=_YEAR_SECONDS):
            raise WakeupPlanError("at must be in the future and within one year")
        return {"kind": "at", "mode": "once", "at": at.isoformat().replace("+00:00", "Z")}

    if kind == "task_terminal":
        task_id = _as_id(args.get("task_id"))
        events = args.get("events")
        if (not isinstance(events, list) or not 1 <= len(events) <= len(_TERMINAL_EVENTS)
                or any(not isinstance(event, str) or event not in _TERMINAL_EVENTS for event in events)
                or len(set(events)) != len(events)):
            raise WakeupPlanError("select distinct terminal task events")
        seconds = _as_int(args.get("expires_in_seconds", _DEFAULT_EVENT_WAIT_SECONDS), 60, _YEAR_SECONDS,
                          "expires_in_seconds")
        # A timeout closes the subscription quietly. The native terminal-state
        # snapshot can enqueue a matching event at registration time.
        return {
            "kind": "event", "mode": "once", "filter_task_id": task_id, "event_types": sorted(events),
            "expires_in_seconds": seconds, "on_timeout": "end",
        }

    return {
        "kind": "every", "mode": "continuous",
        "interval_seconds": _as_int(args.get("interval_seconds"), 900, _YEAR_SECONDS, "interval_seconds"),
        "max_fires": _as_int(args.get("max_fires"), 1, 4, "max_fires"),
    }
