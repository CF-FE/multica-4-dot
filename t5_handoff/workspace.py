"""A workspace writer boundary predates discovery of its first incoming request."""
from datetime import datetime

from .observe import digest, require

ACTION = "business.approval-relay"


def timestamp(value):
    stamp = datetime.fromisoformat(value)
    require(stamp.utcoffset() is not None, "boundary_timezone")
    return stamp


def record_workspace(state, workspace, rule, receipt, cursor, now):
    """Only for a trusted operator holding both locks, after an empty final page."""
    require(rule and rule["enabled"] is True and rule["delegation_id"]
            and rule["instance_id"] == receipt["instance_id"] == "tencent"
            and receipt["workspace_id"] == workspace and receipt["project_id"] == "*"
            and receipt["scope"] == "all-projects-v1"
            and receipt["delegation_id"] == rule["delegation_id"]
            and receipt["action"] == ACTION and receipt["endpoint"] == "accepted"
            and receipt["recipient"] == "cloud-dot" and receipt["cleared"] is True
            and type(cursor) is int and cursor >= 0, "workspace_not_ready")
    plans = receipt["plans"]
    require(set(plans) == {"work","rest"} and plans["work"]["id"] != plans["rest"]["id"]
            and all(item["id"] and item["revision"] and item["stopped"] is True
                    and timestamp(item["at"]) <= now for item in plans.values())
            and timestamp(rule["eligible_after"]) <= now, "workspace_not_stopped")
    records = state.setdefault("delegations", {})
    previous = records.get(workspace)
    if previous:
        if previous["mode"] == "managed":
            require(previous["rule_hash"] == digest(rule) and previous["receipt"] == receipt,
                    "workspace_already_managed")
            return previous
        require(previous["mode"] == "returned" and cursor >= previous["standard"]["after_cursor"]
                and now > timestamp(previous["standard"]["after_utc"]), "workspace_gap_unverified")
        state.setdefault("delegation_history", {}).setdefault(workspace, []).append(previous)
    history = state.get("delegation_history", {}).get(workspace, [])
    require(all(item["delegation_id"] != rule["delegation_id"] for item in history), "delegation_reused")
    record = dict(mode="managed", generation=previous["generation"]+1 if previous else 1,
                  rule_hash=digest(rule), delegation_id=rule["delegation_id"], receipt=receipt,
                  standard=dict(after_cursor=cursor, after_utc=now.isoformat()))
    records[workspace] = record
    return record


def derive(record, rule, grant, pid):
    """Compute a project view. Never substitute the sweep's cursor or wall clock."""
    require(record["mode"] in ("managed", "drain") and grant and rule and rule["enabled"] is True
            and grant["source"] == "workspace" and grant["project_id"] == pid
            and grant["workspace_id"] == record["receipt"]["workspace_id"]
            and grant["instance_id"] == rule["instance_id"] == "tencent"
            and record["delegation_id"] == rule["delegation_id"] == grant["delegation_id"]
            and digest(rule) == record["rule_hash"] and pid not in rule.get("excluded_projects", [])
            and grant["actions"] == {ACTION: {"endpoint": "accepted"}}
            and grant["recipient"] == "cloud-dot", "workspace_authority_changed")
    cut = record["standard"]
    floor = max(timestamp(cut["after_utc"]), timestamp(grant["eligible_after"]))
    return dict(grant, mode=record["mode"], generation=record["generation"],
                old_writer_stopped=True, cutover_ref=record["delegation_id"],
                witness="g8-private-approval", standard=dict(after_cursor=cut["after_cursor"],
                                                           after_utc=floor.isoformat()))


def narrow(record, old, new):
    """Apply only a monotonic restriction without changing the original boundary."""
    require(record["rule_hash"] == digest(old), "workspace_rule_drift")
    if not new or not new["enabled"]:
        record["mode"] = "revoked"
        return
    flags = ("relay_enabled", "report_enabled")
    require(all(old.get(flag, True) or not new.get(flag, True) for flag in flags)
            and set(old["excluded_projects"]) <= set(new["excluded_projects"])
            and all(old.get(k) == new.get(k) for k in old.keys() | new.keys()
                    if k not in (*flags, "excluded_projects")), "stop_and_reconcile_before_scope_change")
    record["rule_hash"] = digest(new)
    if not new.get("relay_enabled", True):
        record["mode"] = "drain" if new.get("report_enabled", True) else "revoked"


def handback(state, workspace, receipt):
    """A returned generation cannot be reactivated by restoring an old grant."""
    cut = state["delegations"][workspace]
    require(cut["mode"] in ("drain", "revoked") and receipt["delegation_id"] == cut["delegation_id"]
            and receipt["workspace_id"] == workspace and receipt["generation"] == cut["generation"]
            and receipt["cleared"] is True and receipt["handover_ref"]
            and receipt["backend_confirmed"] is True and receipt["mailbox_confirmed"] is True,
            "workspace_handback_unverified")
    cut.update(mode="returned", handback=receipt)
