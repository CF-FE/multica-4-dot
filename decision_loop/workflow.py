"""Join the native decision, comment and feedback contracts at one original checkpoint."""
from datetime import datetime

from .checkpoint import canonical, label
from .decision import decide
from .feedback import (
    DecisionFeedbackPort, reconcile_feedback_once, record_feedback, retry_feedback, retry_transport_errors,
)
from .receipt import _KIND as RESULT_RECEIPT, _report as validate_report, result_receipt
from .runtime import native_note


ADOPTION = "decision-loop-application-v1"
COMPLETE = {"suggested", "abstain", "needs_review", "needs_replan", "unavailable"}


def choose(runtime, service, request, *, fixed_candidate=None):
    cp = runtime.checkpoint
    key = label(request.get("question_key"), "question_key")
    prior = cp.entry(ADOPTION, key)
    result = decide(cp, service, request, fixed_candidate=fixed_candidate, read_only=prior is not None)
    # Store only the binding needed by the application step. A later recommendation
    # can be read, but can never overwrite a route the lead already registered.
    saved = {k: result[k] for k in ("status", "request_id", "decision_id", "candidate_id") if k in result}
    cp.freeze("choice-readback", key, {"question_key": key})
    cp.save("choice-readback", key, saved)
    if "decision_id" in saved and saved["status"] in COMPLETE:
        cp.freeze("complete-choice-readback", key, saved)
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


def _application_decision(cp, note):
    if note["recommended"] is not None:
        return note["decision_id"], note["recommended"]
    key = note["question_key"]
    verified = cp.entry("complete-choice-readback", key)
    decision = verified["input"] if verified else cp.load("choice-readback", key)
    if (decision and decision["status"] in COMPLETE and decision.get("request_id") == note["request_id"]
            and note["decision_id"] in (None, decision.get("decision_id"))):
        return decision.get("decision_id"), decision.get("candidate_id")
    return None, None


def _application_feedback(cp, note, receipt, decision_id, recommended, port):
    related = [entry for entry in cp.entries("decision-feedback")
               if entry["input"]["kind"] == "application" and entry["input"]["decision_ids"] == [decision_id]]
    previous = max(related, key=lambda entry: entry["input"]["revision"], default=None)
    if previous:
        event = previous["input"]
        # Some earlier clients wrote a provisional null recommendation before
        # the service finished. Keep that revision and repair the same event.
        if not (note["recommended"] is None and recommended is not None and event["revision"] == 1
                and event["payload"]["recommended_candidate_id"] is None):
            return retry_feedback(cp, event["event_id"], event["revision"], port)
    refs = note["evidence_refs"] + ["multica:comment:" + receipt["comment_id"]]
    selected = note["effective"]
    event = _event(cp, decision_id, "application", receipt["observed_at"], "unknown",
                   {"application_status": "applied" if not note["manual_basis"] and note["recommended"] == selected
                    else "not_applied",
                    "recommended_candidate_id": recommended, "effective_candidate_id": selected,
                    "reason_codes": [note["reason"]], "evidence_refs": refs},
                   revision=2 if previous else 1, prior=1 if previous else None)
    feedback = record_feedback(cp, event, port)
    if previous:
        cp.save_feedback_attempt(previous["key"], {
            "status": "superseded", "event_id": feedback["event_id"], "revision": 1,
            "kind": "application", "decision_ids": [decision_id],
        })
    return feedback


def apply_route(runtime, data, port=None, *, reconcile_only=False):
    cp = runtime.checkpoint
    key = label(data["question_key"], "question_key")
    selected = label(data["candidate_id"], "candidate_id")
    # An application is a claim about ONE business route. Preserve the first
    # frozen adoption even when a late suggestion changes the query readback.
    history = cp.entry(ADOPTION, key)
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
    receipt = native_note(runtime, ADOPTION, key, note, reconcile_only=reconcile_only)
    response = {"application": note, "receipt": receipt}
    decision_id, recommended = _application_decision(cp, note)
    if receipt["status"] == "posted" and decision_id:
        response["feedback"] = _application_feedback(cp, note, receipt, decision_id, recommended, port)
        cp.save(ADOPTION, key, dict(receipt, feedback_prepared=True, feedback_recommended=recommended))
    return response


def _bind_result_execution(cp, intent):
    binding = cp.entry("outcome-unit", "result")
    if binding is None:
        previous = cp.entries("outcome-observation")
        # Preserve the execution used by the feedback already prepared under
        # the previous implementation.
        references = set()
        if len(previous) > 1:
            for entry in cp.entries("decision-feedback"):
                event = entry["input"]
                refs = event["payload"].get("result_refs")
                if event["kind"] == "result" and isinstance(refs, list):
                    references.update(ref for ref in refs if isinstance(ref, str))
        original = None
        for observation in previous:
            receipt = cp.load(RESULT_RECEIPT, observation["key"]) or {}
            if ("multica:comment:" + str(receipt.get("comment_id"))) in references:
                original = observation
                break
            if original is None and (observation["receipt"] or {}).get("feedback_prepared"):
                original = observation
        original = original or (previous[0] if previous else None)
        anchor = original["key"] if original else intent
        try:
            _, bound = cp.freeze("outcome-unit", "result", {"intent": anchor})
        except ValueError:
            bound = cp.entry("outcome-unit", "result")["input"]
    else:
        bound = binding["input"]
    if bound["intent"] != intent:
        raise ValueError("this checkpoint already binds another action or version; use its own execution checkpoint")


def report_result(runtime, data, port=None, *, reconcile_only=False, existing_work_only=False):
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
    report = validate_report(report)
    decision_id = report["decision_id"]
    intent = canonical([report["action_id"], report["target_version"]])
    original = cp.entry(RESULT_RECEIPT, intent)
    first_legacy_result = existing_work_only and original is None
    if first_legacy_result and cp.entries(RESULT_RECEIPT):
        raise ValueError("this checkpoint already binds another action or version; reconcile its original result receipt")
    if decision_id or first_legacy_result:
        applications = [x for x in cp.entries(ADOPTION)
                        if (x["receipt"] or {}).get("status") == "posted"
                        and (not decision_id or decision_id in (
                            x["input"]["decision_id"], _application_decision(cp, x["input"])[0]))]
        if len(applications) != 1:
            raise ValueError("no unique original checkpoint application receipt; use the original project workflow")
    if observed_at is not None:
        if datetime.fromisoformat(observed_at.replace("Z", "+00:00")).utcoffset() is None:
            raise ValueError("observed_at must include timezone")
    native_report = report
    record_observation = decision_id and report["outcome"] != "unknown"
    if record_observation:
        if original and original["input"]["decision_id"] is None:
            # The lead can explicitly link a late decision to a result that
            # already has an attributable original comment.
            native_report = dict(report, decision_id=None)
            if original["input"] != native_report:
                raise ValueError("reconcile the original action receipt before linking its decision")
            reconcile_only = True
    if (decision_id or first_legacy_result) and report["outcome"] != "unknown":
        _bind_result_execution(cp, intent)
    if record_observation:
        cp.freeze("outcome-observation", intent, data)
    receipt = result_receipt(cp, runtime.native, native_report, reconcile_only=reconcile_only)
    response = {"receipt": receipt}
    if receipt.get("status") == "posted" and decision_id:
        row = next((r for r in runtime.native.comments(runtime.context) if r["id"] == receipt["comment_id"]), None)
        if not row:
            return {**response, "feedback": {"status": "pending", "reason": "original_comment_unavailable"}}
        refs = list(report["evidence_refs"])
        # Failure of this attempt is not failure of the entire Issue. Actual
        # business acceptance may follow later in a separate feedback revision.
        event = _event(cp, decision_id, "result", observed_at or row["created_at"],
                       "unknown" if execution == "unknown" else "ended",
                       {"execution_status": execution,
                        "quality_status": quality, "result_refs": ["multica:comment:" + row["id"]],
                        "evidence_refs": refs}, execution_ref=execution_ref)
        response["feedback"] = record_feedback(cp, event, port)
        cp.save("outcome-observation", intent, {"feedback_prepared": True})
    return response


def flush_frozen_feedback(checkpoint, port):
    """Try every prepared event, leaving independent failures for a later call."""
    def reconcile(event_id, revision):
        try:
            return reconcile_feedback_once(checkpoint, event_id, revision, port)
        except (KeyError, ValueError, OSError) as exc:
            return {"event_id": event_id, "revision": revision,
                    "status": "pending", "reason": type(exc).__name__}

    receipts = []
    for entry in checkpoint.entries("decision-feedback"):
        if (entry["receipt"] or {}).get("status") not in ("confirmed", "superseded"):
            event = entry["input"]
            receipts.append(reconcile(event.get("event_id"), event.get("revision")))
    retry_transport_errors(receipts, port, reconcile)
    return {"status": "confirmed" if all(x["status"] in ("confirmed", "superseded") for x in receipts) else "pending",
            "receipts": receipts, "unresolved_native": []}


def flush_feedback(runtime, service):
    cp = runtime.checkpoint
    # A process can exit between a committed native comment and freezing its
    # feedback. Read the original note/receipt only, without replaying a native write.
    unresolved = []
    for entry in cp.entries(ADOPTION):
        note = entry["input"]
        cached = entry["receipt"] or {}
        key = note["question_key"]
        try:
            decision_id, recommended = _application_decision(cp, note)
            if not decision_id:
                question = cp.entry("decision", key)
                if not question or not question["claimed"] or "rejection_id" in (question["receipt"] or {}):
                    continue
                if service is not None and note["manual_basis"]:
                    frozen = dict(question["input"], question_key=key)
                    fixed = frozen.pop("fixed_candidate")
                    choose(runtime, service, frozen, fixed_candidate=fixed)
                    decision_id, recommended = _application_decision(cp, note)
            if (cached.get("feedback_prepared") and decision_id
                    and cached.get("feedback_recommended", note["recommended"]) == recommended):
                continue
            data = {"question_key": note["question_key"], "candidate_id": note["effective"],
                    "reason": note["reason"], "manual_basis": note["manual_basis"],
                    "evidence_refs": note["evidence_refs"]}
            if "feedback" not in apply_route(runtime, data, reconcile_only=True):
                unresolved.append(entry["operation_id"])
        except (KeyError, ValueError, OSError):
            unresolved.append(entry["operation_id"])
    for entry in cp.entries("outcome-observation"):
        if not (entry["receipt"] or {}).get("feedback_prepared"):
            try:
                if "feedback" not in report_result(runtime, entry["input"], reconcile_only=True):
                    unresolved.append(entry["operation_id"])
            except (KeyError, ValueError, OSError):
                unresolved.append(entry["operation_id"])
    if service is None:
        return {"status": "pending", "reason": "service_unconfigured", "unresolved_native": unresolved}
    result = flush_frozen_feedback(cp, DecisionFeedbackPort(cp.caller_scope, service.call))
    if unresolved:
        result.update(status="pending", unresolved_native=unresolved)
    return result
