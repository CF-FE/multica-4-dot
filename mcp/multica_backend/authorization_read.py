"""Read-only projection for the single enrolled Tencent connector."""
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPSConnection
import json
import ssl
from uuid import UUID

from pathlib import Path

READERS = Path("/opt/multica-backend/readers.json")


def routes(instance_id, instance, args):
    if len(instance.principals) != 1:
        raise PermissionError()
    selected = []
    for row in json.loads(READERS.read_bytes()):
        if (row["instance_id"] != instance_id or not isinstance(row["connector"], list)
                or instance.expected_user_id not in row["connector"]
                or any(row[k] != args[k] for k in ("workspace_id", "project_id"))
                or any(k in args and args[k] != row[k] for k in ("issue_id", "scope"))):
            continue
        selected.append(row)
    if not selected or len({r["scope"] for r in selected}) != len(selected):
        raise PermissionError()
    return selected


DESCRIPTIONS = {
    "list_authorizations": "List visible Guard bindings, latest activity first. Match the project, issue and action before using the returned scope. Not a grant.",
    "get_authorization": "Read one binding using the exact scope returned by list_authorizations for this project, issue and action. Never guess a scope. Not an execution receipt.",
    "check_authorization": "Read diagnostic blockers only. Never issues a ticket or authorizes execution.",
    "get_authorization_receipt": "Reconcile one execution ID without retrying it. Missing means unknown.",
    "list_authorization_events": "Page through recorded baseline, ticket states and registrations. No comment text.",
    "list_authorization_policies": "Read enforced policy requirements. Visibility confers no rights.",
}


def fetch(instance, scope):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations("/opt/multica-backend/guard.pem")
    with closing(HTTPSConnection("10.207.56.3", 18443, timeout=10, context=context)) as conn:
        conn.request("POST", "/v1/authorization/read", json.dumps({"viewer": instance.expected_user_id, "scopes": [scope]}),
                     {"Authorization": "Bearer " + instance.token, "Content-Type": "application/json"})
        with conn.getresponse() as r:
            if r.status in (401, 403, 404):
                raise PermissionError()
            if r.status != 200:
                raise ValueError()
            raw = r.read(1048577)
            if len(raw) > 1048576 or r.length:
                raise ValueError()
            return json.loads(raw)


def instant(value):
    t = datetime.fromisoformat(value)
    if not t.tzinfo:
        raise ValueError()
    return t.astimezone(timezone.utc)


def delegation(flags, scope):
    if "delegation" not in flags:
        return {"state": "not_collected"}
    row = flags["delegation"]
    if row == {"state": "none"}:
        return row
    if not isinstance(row, dict) or row.get("state") != "recorded":
        return {"state": "UNKNOWN"}
    if row.get("scope") != scope:
        raise PermissionError()
    keys = ("state", "scope", "scope_kind", "principal", "delegate", "approver", "revision",
            "request_revision", "request_id", "decision", "status", "impact")
    if (row.get("scope_kind") not in ("issue", "project", "workspace")
            or row.get("status") not in ("active", "paused", "revoked", "retired", "expired", "not_started", "unverified")
            or row.get("decision") not in ("pending", "approve", "reject", "return", "escalate")
            or row.get("impact") not in ("writer_recheck_required", "stop_and_reconcile")
            or any(type(row.get(k)) is not int or row[k] < 1 for k in ("revision", "request_revision"))
            or not all(isinstance(row.get(k), str) and row[k] for k in ("principal", "delegate", "request_id"))
            or row.get("approver") not in (None, row["delegate"])):
        return {"state": "UNKNOWN"}
    return {k: row.get(k) for k in keys}


def project(data, name, args, card):
    events = []
    for row in data["events"]:
        if row["scope"] != card["scope"] or any(row[k] != card[k] for k in ("workspace_id", "project_id", "issue_id")):
            raise PermissionError()
        event = {k: row[k] for k in ("event_id", "scope", "workspace_id", "project_id", "issue_id",
                                    "at", "level", "action", "purpose", "kind", "execution_id",
                                    "status", "reason", "remaining")}
        if any(isinstance(v, (dict, list)) for v in event.values()):
            raise ValueError()
        for k in ("authority", "source_revision", "logical_id", "source_id", "sync_at"):
            value = row.get(k)
            if value is not None and type(value) not in (str, int):
                raise ValueError()
            event[k] = value if value is not None else "UNKNOWN"
        if event["authority"] not in ("multica", "guard_signed", "UNKNOWN"):
            raise ValueError()
        events.append(event)
    events.sort(key=lambda e: (instant(e["at"]), e["event_id"]), reverse=True)
    if len(events) > 500 or len({e["event_id"] for e in events}) != len(events):
        raise ValueError()
    baseline, = [e for e in events if e["kind"] == "baseline"]
    info = {k: data["binding"][k] for k in ("decision_id", "agent", "candidate", "independent",
                                          "max_uses", "valid_from", "valid_until")}
    if any(isinstance(v, (list, dict)) for v in info.values()):
        raise ValueError()
    now = datetime.now(timezone.utc)
    result = dict(as_of=now.isoformat(), authorization="UNKNOWN", coverage_start=baseline["at"],
                  coverage="baseline + latest ticket states + registrations only; revocations and denials not listed")
    result["applicability"] = {k: baseline[k] for k in (
        "scope", "workspace_id", "project_id", "issue_id", "action", "level", "purpose"
    )}
    for key in ("authority", "source_revision", "logical_id", "source_id", "sync_at"):
        if any(row[key] != baseline[key] for row in events):
            raise ValueError()
        result[key] = baseline[key]
    if args.get("action", baseline["action"]) != baseline["action"] and not name.startswith("list_"):
        raise PermissionError()
    if name == "get_authorization":
        return dict(result, binding=info, baseline=baseline, delegation=delegation(data["flags"], card["scope"]),
                    source_ids=[str(UUID(str(i))) for i in data["sources"]])
    if name == "check_authorization":
        blockers = []
        flags = data["flags"]
        if flags["attestation_present"] is not True:
            blockers.append("independent_source_check_missing")
        if flags["signal_present"] is not False:
            blockers.append("revocation_signal_needs_scope_check")
        if baseline["status"] != "active":
            blockers.append(baseline["status"])
        if baseline["remaining"] <= 0:
            blockers.append("quota_exhausted")
        if now < instant(info["valid_from"]) or (info["valid_until"] and now >= instant(info["valid_until"])):
            blockers.append("outside_period")
        return dict(result, baseline=baseline, blockers=blockers, requires_owner_recheck=True,
                    unchecked=["live_run", "revocation", "business_evidence", "independent_review", "exact_attestation_refs"])
    if name == "get_authorization_receipt":
        matches = [e for e in events if e["execution_id"] == args["execution_id"].lower()]
        return dict(result, receipt=next((e for e in matches if e["kind"] == "execution"),
                                        matches[0] if matches else "UNKNOWN"))
    if name == "list_authorizations":
        events = [dict(baseline, decision_id=info["decision_id"], at=events[0]["at"], kind="binding")]
    elif name == "list_authorization_policies":
        events = [dict(baseline, independent=info["independent"], path="enforced", kind="policy")]
    rows = [e for e in events if all(args.get(k, e[k]) == e[k] for k in ("status", "level", "action"))
            and ("since" not in args or instant(e["at"]) >= instant(args["since"]))
            and ("until" not in args or instant(e["at"]) < instant(args["until"]))]
    return dict(result, items=rows)


def query(instance, cards, name, args, reader):
    # Never combine authority, coverage or quota across scopes.
    for card in cards:
        reader.get_issue(card["issue_id"])
    results = [project(fetch(instance, card["scope"]), name, args, card) for card in cards]
    if not name.startswith("list_"):
        result, = results
        return result
    if len(results) == 1:
        result = results[0]
        rows = result.pop("items")
    else:
        rows = [item for response in results for item in response.pop("items")]
        rows.sort(key=lambda e: (instant(e["at"]), e["event_id"]), reverse=True)
        if len({e["event_id"] for e in rows}) != len(rows):
            raise ValueError()
        result = dict(authorization="UNKNOWN", as_of=datetime.now(timezone.utc).isoformat(),
                      scopes=results)
    start = 0
    if "after" in args:
        indices = [i for i, e in enumerate(rows) if e["event_id"] == args["after"]]
        if not indices:
            return {"error": {"code": "invalid_cursor"}}
        start = indices[0] + 1
    end = start + args.get("limit", 20)
    return dict(result, items=rows[start:end], complete=end >= len(rows),
                after=rows[end-1]["event_id"] if end < len(rows) else None)
