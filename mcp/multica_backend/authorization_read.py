"""Read-only projection for the single enrolled Tencent connector."""
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPSConnection, HTTPException
import logging
from time import monotonic
import json
import ssl
from uuid import UUID, uuid4

from .multica_api import MulticaAPIError

from pathlib import Path

READERS = Path("/opt/multica-backend/readers.json")


def routes(instance_id, instance, args):
    if len(instance.principals) != 1:
        raise Denied()
    selected = []
    for row in json.loads(READERS.read_bytes()):
        if (row["instance_id"] != instance_id or not isinstance(row["connector"], list)
                or instance.expected_user_id not in row["connector"]
                or any(row[k] != args[k] for k in ("workspace_id", "project_id"))
                or any(k in args and args[k] != row[k] for k in ("issue_id", "scope"))):
            continue
        selected.append(row)
    if not selected or len({r["scope"] for r in selected}) != len(selected):
        raise Denied()
    return selected


DESCRIPTIONS = {
    "list_authorizations": "List visible Guard bindings, latest activity first. Match the project, issue and action before using the returned scope. Not a grant.",
    "get_authorization": "Read one binding using the exact scope returned by list_authorizations for this project, issue and action. Never guess a scope. Not an execution receipt.",
    "check_authorization": "Read diagnostic blockers only. Never issues a ticket or authorizes execution.",
    "get_authorization_receipt": "Reconcile one execution ID without retrying it. Missing means unknown.",
    "list_authorization_events": "Page through recorded baseline, ticket states and registrations. No comment text.",
    "list_authorization_policies": "Read enforced policy requirements. Visibility confers no rights.",
}


class Denied(Exception):
    """Uniform denial for invisible objects and failed identity checks."""


class ResponseStatus(Exception):
    def __init__(self, status):
        self.status = status


def fetch(instance, scope, trace):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations("/opt/multica-backend/guard.pem")
    with closing(HTTPSConnection("10.207.56.3", 18443, timeout=10, context=context)) as conn:
        conn.request("POST", "/v1/authorization/read", json.dumps({"viewer": instance.expected_user_id, "scopes": [scope]}),
                     {"Authorization": "Bearer " + instance.token, "Content-Type": "application/json", "X-Guard-Trace": trace})
        with conn.getresponse() as r:
            if r.status in (401, 403, 404):
                raise Denied()
            if r.status != 200:
                raise ResponseStatus(r.status)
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
        raise Denied()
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
            raise Denied()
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
    if (any(isinstance(v, (list, dict)) for v in info.values())
            or type(info["independent"]) is not bool or type(info["max_uses"]) is not int
            or type(baseline["remaining"]) is not int or baseline["level"] not in ("L2", "L3")
            or not isinstance(baseline["action"], str) or not baseline["action"]):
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
        raise Denied()
    if name == "get_authorization":
        return dict(result, binding=info, baseline=baseline, delegation=delegation(data["flags"], card["scope"]),
                    source_ids=[str(UUID(str(i))) for i in data["sources"]])
    if name == "check_authorization":
        blockers = []
        flags = data["flags"]
        if flags.get("purpose_unverified") is True:
            blockers.append("purpose_or_limit_unverified")
        # A later comment rotates the current challenge even after a successful registration.
        # This projection never proves that the independent source itself is absent.
        current = flags["attestation_present"]
        attestation = "present" if current is True else "absent" if current is False else "unknown"
        if flags["signal_present"] is not False:
            blockers.append("revocation_signal_needs_scope_check")
        if baseline["status"] != "active":
            blockers.append(baseline["status"])
        if baseline["remaining"] <= 0:
            blockers.append("quota_exhausted")
        if now < instant(info["valid_from"]) or (info["valid_until"] and now >= instant(info["valid_until"])):
            blockers.append("outside_period")
        return dict(result, baseline=baseline, blockers=blockers, current_attestation=attestation, requires_owner_recheck=True,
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


def read(instance_id, instance, name, args, make_reader):
    if name.startswith("list_"):
        try:
            bounds = [instant(args[k]) for k in ("since", "until") if k in args]
            if len(bounds) == 2 and bounds[0] >= bounds[1]:
                raise ValueError()
        except (TypeError, ValueError, OverflowError):
            return {"error": {"code": "invalid_arguments"}}
    trace = uuid4().hex
    start = monotonic()
    stage = "configuration"
    status = None
    code = "internal_error"
    try:
        cards = routes(instance_id, instance, args)
        reader = make_reader()
        stage = "native"
        for card in cards:
            reader.get_issue(card["issue_id"])
        results = []
        for card in cards:
            stage = "guard"
            data = fetch(instance, card["scope"], trace)
            stage = "projection"
            results.append(project(data, name, args, card))
        return combine(results, name, args)
    except Denied:
        return {"error": {"code": "scope_unavailable"}}
    except MulticaAPIError as exc:
        if exc.http_status in (401, 403, 404) or exc.code in {
            "forbidden", "unauthenticated", "identity_mismatch", "scope_mismatch", "not_found_or_hidden"
        }:
            return {"error": {"code": "scope_unavailable"}}
        status = exc.http_status
        if exc.code == "timeout" or status in (408, 504):
            code = "timeout"
        elif exc.code in {"schema_drift", "response_too_large", "invalid_json"}:
            code = "invalid_response"
        elif exc.code in {"http_error", "transport_error", "rate_limited"}:
            code = "upstream_unavailable"
    except ResponseStatus as exc:
        status = exc.status
        if status in (408, 504):
            code = "timeout"
        elif status == 502:
            code = "invalid_response"
        elif status == 429 or (status >= 503 and status < 600):
            code = "upstream_unavailable"
        elif status != 500:
            code = "invalid_response"
    except TimeoutError:
        code = "timeout"
    except (FileNotFoundError, PermissionError, ssl.SSLCertVerificationError):
        code = "configuration_error"
    except (OSError, HTTPException):
        code = "configuration_error" if stage == "configuration" else "upstream_unavailable"
    except (ValueError, KeyError, IndexError, TypeError, OverflowError, RecursionError):
        code = "configuration_error" if stage == "configuration" else "invalid_response"
    except Exception:
        # Never attach native bodies, credentials, arguments or exception messages.
        code = "internal_error"
    retryable = code in ("timeout", "upstream_unavailable")
    logging.getLogger(__name__).warning(
        "guard_read trace=%s tool=%s stage=%s code=%s status=%s elapsed_ms=%d",
        trace, name, stage, code, status, (monotonic() - start) * 1000,
    )
    # A valid diagnostic read with no trustworthy answer must never look like an empty list.
    return {"ok": False, "read_status": "unavailable", "authorization": "UNKNOWN",
            "diagnostic": {"code": code, "stage": stage, "trace_id": trace, "retryable": retryable}}


def combine(results, name, args):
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
