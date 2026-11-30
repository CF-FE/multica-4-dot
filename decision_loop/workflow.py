"""Join the native decision, comment and feedback contracts at one original checkpoint."""
from datetime import datetime

from .checkpoint import canonical, label
from .decision import decide
from .feedback import DecisionFeedbackPort, record_feedback
from .receipt import result_receipt
from .runtime import native_note


def choose(runtime, service, request, *, fixed_candidate=None):
    cp = runtime.checkpoint
    key = label(request.get("question_key"), "question_key")
    prior = cp.entry("decision-loop-application-v1", key)
    result = decide(cp, service, request, fixed_candidate=fixed_candidate, read_only=prior is not None)
    # Store only the binding needed by the application step. A later recommendation
    # can be read, but can never overwrite a route the lead already registered.
    saved = {k: result[k] for k in ("status", "request_id", "decision_id", "candidate_id") if k in result}
    cp.freeze("choice-readback", key, {"question_key": key})
    cp.save("choice-readback", key, saved)
    if prior:
        result["prior_application"] = {"selection": prior["input"], "receipt": prior["receipt"]}
    return result


def _event(cp, decision_id, kind, when, state, payload, *, execution_ref=None, revision=1, prior=None):
    datetime.fromisoformat(when.replace("Z", "+00:00"))
    unit = cp.checkpoint_id
    row = {"unit_id": unit, "state": {"ended": "ended", "unknown": "unknown"}.get(state, "pending"),
           "expects_result": True}
    event = {"kind": kind, "revision": revision, "decision_ids": [decision_id],
             "subject_ref": {"task_id": cp.issue_id, "unit_id": unit, "unit_id_source": "adapter"},
             "execution_state": state, "observed_at": when,
             "coverage_observation": {"scope_ref": cp.issue_id, "observed_at": when,
                                      "scope_complete": False, "units": [row]}, "payload": payload}
    if execution_ref is not None:
        event["execution_ref"] = execution_ref
        row["execution_ref"] = execution_ref
    if prior is not None:
        event["supersedes_revision"] = prior
    return event


def _refs(value):
    if not isinstance(value, list) or not value:
        raise ValueError("evidence_refs requires original evidence")
    return [label(x, "evidence reference") for x in value]


def apply_route(runtime, data, port=None, *, reconcile_only=False):
    cp = runtime.checkpoint
    key = label(data["question_key"], "question_key")
    selected = label(data["candidate_id"], "candidate_id")
    # An application is a claim about ONE business route. Preserve the first
    # frozen adoption even when a late suggestion changes the query readback.
    adoption_kind = "decision-loop-application-v1"
    history = cp.entry(adoption_kind, key)
    question = cp.entry("decision", key)
    decision = cp.load("choice-readback", key)
    if not question or not decision:
        raise ValueError("read back the original choice in this checkpoint first")
    candidate = next((x for x in question["input"]["choices"] if x["candidate_id"] == selected
                      and (x.get("metadata") or {}).get("executable", True)), None)
    if not candidate:
        raise ValueError("selected candidate outside eligible snapshot")
    manual = data.get("manual_basis")
    if manual is not None:
        label(manual, "manual_basis")
    if not history and decision["status"] not in ("direct", "suggested"):
        if not manual or decision["status"] in ("stale", "rejected", "conflict", "no_candidate"):
            raise ValueError("manual takeover requires a viable current snapshot and original authority")
    if question["input"]["fixed_candidate"] not in (None, selected):
        raise ValueError("selected action conflicts with fixed rule")
    note = {"question_key": key, "checkpoint_id": cp.checkpoint_id, "request_id": question["operation_id"],
            "decision_id": decision.get("decision_id"), "recommended": decision.get("candidate_id"),
            "effective": selected, "parameters": candidate["parameters"], "reason": label(data["reason"], "reason"),
            "manual_basis": manual, "evidence_refs": _refs(data["evidence_refs"])}
    if history:
        note.update({k: history["input"][k] for k in ("decision_id", "recommended")})
    receipt = native_note(runtime, adoption_kind, key, note, reconcile_only=reconcile_only)
    response = {"application": note, "receipt": receipt}
    if receipt["status"] == "posted" and note["decision_id"]:
        refs = note["evidence_refs"] + ["multica:comment:" + receipt["comment_id"]]
        event = _event(cp, note["decision_id"], "application", receipt["observed_at"],
                       "unknown", {"application_status": "applied" if note["recommended"] == selected else "not_applied", "recommended_candidate_id": note["recommended"],
                                   "effective_candidate_id": selected, "reason_codes": [note["reason"]],
                                   "evidence_refs": refs})
        response["feedback"] = record_feedback(cp, event, port)
        cp.save(adoption_kind, key, dict(receipt, feedback_prepared=True))
    return response


def report_result(runtime, data, port=None, *, reconcile_only=False):
    cp = runtime.checkpoint
    report = dict(data)
    execution = report.pop("execution_status", "unknown")
    quality = report.pop("quality_status", "pending")
    execution_ref = report.pop("execution_ref", None)
    if execution not in ("unknown", "completed", "failed", "cancelled") or quality not in ("passed", "failed", "pending", "unknown"):
        raise ValueError("invalid execution or quality status")
    if execution_ref is not None and (not isinstance(execution_ref, dict)
            or not isinstance(execution_ref.get("ids"), dict) or not execution_ref["ids"]
            or not all(isinstance(x, str) and x for x in [execution_ref.get("source"), *execution_ref["ids"].values()])):
        raise ValueError("invalid observed execution reference")
    observed_at = report.pop("observed_at", None)
    if report.get("decision_id"):
        applications = [x for x in cp.entries("decision-loop-application-v1")
                        if x["input"]["decision_id"] == report["decision_id"]
                        and (x["receipt"] or {}).get("status") == "posted"]
        if len(applications) != 1:
            raise ValueError("result needs its original checkpoint application receipt")
    if observed_at is not None:
        if datetime.fromisoformat(observed_at.replace("Z", "+00:00")).utcoffset() is None:
            raise ValueError("observed_at must include timezone")
    if report.get("decision_id") and report.get("outcome") != "unknown":
        cp.freeze("outcome-observation", canonical([report["action_id"], report["target_version"]]), data)
    receipt = result_receipt(cp, runtime.native, report, reconcile_only=reconcile_only)
    response = {"receipt": receipt}
    if receipt.get("status") == "posted" and report.get("decision_id"):
        row = next((r for r in runtime.native.comments(runtime.context) if r["id"] == receipt["comment_id"]), None)
        if not row:
            return {**response, "feedback": {"status": "pending", "reason": "original_comment_unavailable"}}
        refs = list(report["evidence_refs"])
        # Failure of this attempt is not failure of the entire Issue. Actual
        # business acceptance may follow later in a separate feedback revision.
        event = _event(cp, report["decision_id"], "result", observed_at or row["created_at"],
                       "unknown" if execution == "unknown" else "ended",
                       {"execution_status": execution,
                        "quality_status": quality, "result_refs": ["multica:comment:" + row["id"]],
                        "evidence_refs": refs}, execution_ref=execution_ref)
        response["feedback"] = record_feedback(cp, event, port)
        cp.save("outcome-observation", canonical([report["action_id"], report["target_version"]]),
                {"feedback_prepared": True})
    return response


def flush_feedback(runtime, service):
    cp = runtime.checkpoint
    # A process can exit between a committed native comment and freezing its
    # feedback. Read the original note/receipt only, without replaying a native write.
    unresolved = []
    for entry in cp.entries("decision-loop-application-v1"):
        note = entry["input"]
        if note.get("decision_id") and not (entry["receipt"] or {}).get("feedback_prepared"):
            data = {"question_key": note["question_key"], "candidate_id": note["effective"],
                    "reason": note["reason"], "manual_basis": note["manual_basis"],
                    "evidence_refs": note["evidence_refs"]}
            if "feedback" not in apply_route(runtime, data, reconcile_only=True):
                unresolved.append(entry["operation_id"])
    for entry in cp.entries("outcome-observation"):
        if not (entry["receipt"] or {}).get("feedback_prepared"):
            if "feedback" not in report_result(runtime, entry["input"], reconcile_only=True):
                unresolved.append(entry["operation_id"])
    if service is None:
        return {"status": "pending", "reason": "service_unconfigured", "unresolved_native": unresolved}
    port = DecisionFeedbackPort(cp.caller_scope, service.call)
    receipts = []
    for entry in cp.entries("decision-feedback"):
        if (entry["receipt"] or {}).get("status") != "confirmed":
            event = {k: v for k, v in entry["input"].items() if k not in ("event_id", "schema_version", "project_id")}
            receipts.append(record_feedback(cp, event, port))
    return {"status": "confirmed" if not unresolved and all(x["status"] == "confirmed" for x in receipts) else "pending",
            "receipts": receipts, "unresolved_native": unresolved}
