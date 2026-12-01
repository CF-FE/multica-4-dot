"""Optional feedback work scheduled separately from the original business action.

DecisionFeedbackPort and KnowledgeCasePort bind existing authenticated tool
sessions. Their call(name, arguments) must return the decoded tool JSON object.
Transport failures can raise OSError or TimeoutError. Knowledge calls for one
publication must share the same restricted MCP session, including recall.
"""
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import re
from time import sleep
from typing import Callable

from .checkpoint import canonical, label


ToolCall = Callable[[str, dict], dict]
_FEEDBACK = "decision-feedback"
_CASE = "knowledge-case"
_CASH_TERMS = {"cash", "cost", "costs", "price", "pricing", "currency",
               "usd", "eur", "cny", "fee", "fees", "dollar", "dollars"}
_TRANSPORT_ERRORS = {"timeout", "transport_error", "invalid_response", "http_error", "sdk_unavailable"}
_REJECTED_ERRORS = {"invalid_request", "unauthenticated", "forbidden_scope", "not_found"}
_DECISION_ERRORS = _TRANSPORT_ERRORS | _REJECTED_ERRORS | {
    "input_conflict", "request_in_progress", "revision_conflict", "unavailable",
}


@dataclass(frozen=True)
class DecisionFeedbackPort:
    caller_scope: str
    call: ToolCall
    event_json: bool = False
    remaining_seconds: Callable[[], float] | None = None

    def send(self, event):
        arguments = {"event_json": canonical(event)} if self.event_json else event
        return self.call("record_decision_feedback", arguments)


def _decision_scope(checkpoint, port):
    if port.caller_scope != checkpoint.caller_scope:
        raise ValueError("feedback requires the original executor scope")


def _error_code(response):
    if not isinstance(response, dict) or "error" not in response:
        return None
    error = response["error"]
    code = error.get("code") if isinstance(error, dict) else error
    return code if isinstance(code, str) and code in _DECISION_ERRORS else "invalid_response"


def _transport_error(exc):
    if isinstance(exc, TimeoutError):
        return "timeout"
    if len(exc.args) == 1 and isinstance(exc.args[0], str) and exc.args[0] in _TRANSPORT_ERRORS:
        return exc.args[0]
    return "transport_error"


def _usage_without_cash(value):
    # Match the Decision Service v1 ledger's deliberate usage sanitization.
    if isinstance(value, dict):
        return {
            key: _usage_without_cash(item) for key, item in value.items()
            if _CASH_TERMS.isdisjoint(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", key)
                                      .lower().replace("-", "_").split("_"))
        }
    if isinstance(value, list):
        return [_usage_without_cash(item) for item in value]
    return value


def get_feedback(checkpoint, decision_id, port):
    """Read the service ledger and coverage under the original executor scope."""
    _decision_scope(checkpoint, port)
    decision_id = label(decision_id, "decision_id")
    try:
        decision = port.call("get_decision", {"decision_id": decision_id})
    except OSError as exc:
        return {"status": "pending", "reason": _transport_error(exc), "decision_id": decision_id}
    if not isinstance(decision, dict):
        return {"status": "pending", "reason": "invalid_response", "decision_id": decision_id}
    if "error" in decision:
        code = _error_code(decision)
        status = "rejected" if code in _REJECTED_ERRORS else "pending"
        return {"status": status, "reason": code, "decision_id": decision_id}
    subject = decision.get("subject_ref")
    if (decision.get("decision_id") != decision_id
            or decision.get("project_id") != checkpoint.project_id
            or not isinstance(subject, dict)
            or subject.get("task_id") != checkpoint.issue_id
            or subject.get("unit_id") != checkpoint.checkpoint_id
            or not isinstance(decision.get("feedback"), list)
            or not isinstance(decision.get("coverage"), dict)):
        return {"status": "pending", "reason": "decision_readback_unverified", "decision_id": decision_id}
    return {"status": "confirmed", "decision_id": decision_id, "project_id": checkpoint.project_id,
            "feedback": decision["feedback"], "coverage": decision["coverage"]}


def record_feedback(checkpoint, event, port=None, *, existing_event_only=False):
    """Freeze a full v1 feedback revision, deriving IDs from the original scope.

    Supply the v1 event fields except event_id, schema_version and project_id.
    With no port, freeze locally and return its current status. Retry by the
    recorded event ID and revision or by providing the same event again.
    """
    if port is not None:
        _decision_scope(checkpoint, port)
    if not isinstance(event, dict):
        raise ValueError("expected a feedback event object")
    if "event_id" in event:
        raise ValueError("event_id is assigned by the checkpoint")
    if event.get("project_id", checkpoint.project_id) != checkpoint.project_id:
        raise ValueError("feedback project must match the checkpoint")
    if type(event.get("schema_version", 1)) is not int or event.get("schema_version", 1) != 1:
        raise ValueError("feedback requires schema version 1")
    kind = event.get("kind")
    if kind not in ("application", "result", "correction"):
        raise ValueError("invalid feedback kind")
    revision = event.get("revision")
    prior = event.get("supersedes_revision")
    if (type(revision) is not int or not 1 <= revision <= 2**63 - 1
            or (revision == 1 and prior is not None)
            or (revision > 1 and (type(prior) is not int or not 1 <= prior < revision))):
        raise ValueError("invalid feedback revision")
    if datetime.fromisoformat(label(event.get("observed_at"), "observed_at")).utcoffset() is None:
        raise ValueError("observed_at must include the source timezone")
    decisions = event.get("decision_ids")
    subject = event.get("subject_ref")
    payload = event.get("payload")
    if (not isinstance(decisions, list) or not decisions
            or not isinstance(subject, dict) or not isinstance(payload, dict)):
        raise ValueError("feedback requires decision_ids, subject_ref and payload")
    for item in decisions:
        label(item, "decision_id")
    if len(set(decisions)) != len(decisions) or (kind == "application" and len(decisions) != 1):
        raise ValueError("invalid decision association")
    if subject.get("task_id") != checkpoint.issue_id or subject.get("unit_id") != checkpoint.checkpoint_id:
        raise ValueError("feedback subject must match the original Issue and checkpoint")
    if kind == "correction":
        identity = [label(payload.get("target_ref"), "target_ref"), sorted(decisions)]
    else:
        unit = label(subject.get("unit_id"), "unit_id")
        if subject.get("unit_id_source") not in ("native", "adapter"):
            raise ValueError("unit_id_source must be native or adapter")
        observation = event.get("coverage_observation")
        units = observation.get("units") if isinstance(observation, dict) else None
        if not isinstance(units, list) or not any(
            isinstance(row, dict) and row.get("unit_id") == unit for row in units
        ):
            raise ValueError("coverage must observe the original subject unit")
        identity = [unit, decisions[0]] if kind == "application" else [unit]
    event_key = canonical([kind, *identity])
    if existing_event_only:
        original = checkpoint.entry(_FEEDBACK + "-event", event_key)
        if original is None:
            raise ValueError("no frozen legacy feedback event; use the original project workflow")
        event_id = original["operation_id"]
    else:
        event_id, _ = checkpoint.freeze(_FEEDBACK + "-event", event_key, {})
    key = canonical([event_id, revision])
    if kind == "result" and "usage" in payload:
        payload = {**payload, "usage": _usage_without_cash(payload["usage"])}
    checkpoint.freeze(_FEEDBACK, key, {
        **event, "payload": payload,
        "schema_version": 1, "project_id": checkpoint.project_id, "event_id": event_id,
    })
    return retry_feedback(checkpoint, event_id, revision, port)


def retry_feedback(checkpoint, event_id, revision, port=None):
    """Reconcile one frozen feedback revision under its original executor scope."""
    def reconcile(event_id, revision):
        return reconcile_feedback_once(checkpoint, event_id, revision, port)

    first = reconcile(event_id, revision)
    return retry_transport_errors([first], port, reconcile)[0]


def retry_transport_errors(receipts, port, reconcile):
    """Wait once per round, then recheck only the events whose transport failed."""
    if port is None:
        return receipts
    for delay in (5, 10):
        pending = [i for i, row in enumerate(receipts)
                   if row["status"] == "pending" and row.get("reason") == "transport_error"]
        if not pending or (port.remaining_seconds and port.remaining_seconds() <= delay):
            break
        sleep(delay)
        for i in pending:
            if port.remaining_seconds and port.remaining_seconds() <= 0:
                return receipts
            row = receipts[i]
            receipts[i] = reconcile(row["event_id"], row["revision"])
    return receipts


def reconcile_feedback_once(checkpoint, event_id, revision, port=None):
    if port is not None:
        _decision_scope(checkpoint, port)
    label(event_id, "event_id")
    if type(revision) is not int or not 1 <= revision <= 2**63 - 1:
        raise ValueError("invalid feedback revision")
    key = canonical([event_id, revision])
    entry = checkpoint.entry(_FEEDBACK, key)
    if entry is None:
        raise ValueError("unknown feedback revision in this checkpoint")
    frozen, previous = entry["input"], entry["receipt"]
    base = {field: frozen[field] for field in ("kind", "event_id", "revision", "decision_ids")}
    if port is None:
        return previous or dict(base, status="queued")
    if previous is not None and previous["status"] == "confirmed":
        return previous

    def save(result):
        return checkpoint.save_feedback_attempt(key, result)

    def readback():
        ledger = get_feedback(checkpoint, frozen["decision_ids"][0], port)
        if ledger["status"] != "confirmed":
            return dict(base, status=ledger["status"], reason=ledger["reason"])
        matches = [row for row in ledger["feedback"] if isinstance(row, dict)
                   and row.get("event_id") == event_id and row.get("revision") == revision]
        if not matches:
            return None
        if len(matches) != 1:
            return dict(base, status="pending", reason="ambiguous_feedback_readback")
        row = matches[0]
        received = {k: v for k, v in row.items() if k not in {"receipt_id", "is_current"}}
        if canonical(received) != canonical(frozen):
            return dict(base, status="conflict", reason="feedback_revision_conflict")
        if not isinstance(row.get("receipt_id"), str) or not row["receipt_id"]:
            return dict(base, status="pending", reason="missing_feedback_receipt")
        return dict(base, status="confirmed", receipt_id=row["receipt_id"],
                    is_current=row.get("is_current"), coverage=ledger["coverage"])

    result = readback()
    if result is not None:
        return save(result)
    if previous is not None and previous["status"] == "superseded":
        return save(previous)
    for related in frozen["decision_ids"][1:]:
        other = get_feedback(checkpoint, related, port)
        if other["status"] != "confirmed":
            return save(dict(base, status=other["status"], reason=other["reason"]))
    latest = checkpoint.load(_FEEDBACK, key)
    if latest is not None and latest["status"] in ("confirmed", "superseded"):
        return latest
    try:
        receipt = port.send(frozen)
    except OSError as exc:
        return save(dict(base, status="pending", reason=_transport_error(exc)))
    code = _error_code(receipt)
    if code in _REJECTED_ERRORS:
        return save(dict(base, status="rejected", reason=code))
    if code is None and (
        not isinstance(receipt, dict) or receipt.get("received") is not True
        or receipt.get("event_id") != event_id or type(receipt.get("revision")) is not int
        or receipt["revision"] != revision or not isinstance(receipt.get("receipt_id"), str)
        or not receipt["receipt_id"]
    ):
        code = "invalid_response"
    # The ledger proves persistence even when the acknowledgement is malformed.
    result = readback()
    if result is None:
        status = "conflict" if code == "revision_conflict" else "pending"
        return save(dict(base, status=status, reason=code or "feedback_not_yet_visible"))
    if code and result["status"] != "confirmed":
        result["submit_error_code"] = code
        if code == "revision_conflict":
            result["status"] = "conflict"
    return save(result)


@dataclass(frozen=True)
class KnowledgeCasePort:
    """Bind a session whose active knowledge-manager Run resolved this scope."""

    project_id: str
    issue_id: str
    bank_id: str
    call: ToolCall


def recall_cases(port, bank_id, query):
    """Recall current material and expose document references for future prompts."""
    result = port.call("recall", {"bank_id": label(bank_id, "bank_id"), "query": label(query, "query")})
    if not isinstance(result, dict) or not isinstance(result.get("results"), list) or "error" in result:
        raise ValueError("case recall returned no verifiable result list")
    documents = dict.fromkeys(
        row["document_id"] for row in result["results"]
        if isinstance(row, dict) and isinstance(row.get("document_id"), str) and row["document_id"]
    )
    return {**result, "case_refs": [{"bank_id": bank_id, "document_id": item} for item in documents]}


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _read_document(port, target):
    # The restricted MCP exposes an exact native missing-document error.
    missing = f"Document '{target['document_id']}' not found"
    try:
        response = port.call("get_document", target)
    except ValueError as exc:
        if str(exc) == missing:
            return None
        raise
    if not isinstance(response, dict):
        raise ValueError("invalid case document response")
    if response.get("error") == missing:
        return None
    text = response.get("original_text")
    if ("error" in response or response.get("id") != target["document_id"]
            or response.get("bank_id") != target["bank_id"] or not isinstance(text, str)
            or response.get("original_sha256") != _digest(text)):
        raise ValueError("case original failed identity or digest verification")
    return response


def publish_case(checkpoint, case, port=None):
    """Queue or reconcile a knowledge-manager publication, independently of Decision Service.

    Supply intent_key, bank_id, document_id, source_ref, query and mode. Use
    reference for a reviewed equivalent document, append for a sourced addition
    with the reviewed expected_sha256, or create for a reviewed new document.
    Append and create require addition. Creation with recall hits requires
    reviewed_document_ids accounting for each hit. Re-run the same intent
    with a port to reconcile async operations and return the verified case_ref.
    """
    if not isinstance(case, dict) or case.keys() - {
        "intent_key", "bank_id", "document_id", "source_ref", "query", "mode",
        "expected_sha256", "reviewed_document_ids", "addition",
    }:
        raise ValueError("invalid knowledge case fields")
    key = label(case.get("intent_key"), "intent_key")
    bank = label(case.get("bank_id"), "bank_id")
    document = label(case.get("document_id"), "document_id")
    query = label(case.get("query"), "query")
    source = label(case.get("source_ref"), "source_ref")
    mode = case.get("mode")
    if mode not in ("reference", "append", "create"):
        raise ValueError("invalid case mode")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,239}", document):
        raise ValueError("invalid case document ID")
    reviewed = case.get("reviewed_document_ids", [])
    if not isinstance(reviewed, list):
        raise ValueError("reviewed_document_ids must be an array")
    for item in reviewed:
        label(item, "reviewed_document_id")
    addition = label(case.get("addition"), "addition").strip() if mode != "reference" else None
    expected = "new" if mode == "create" else case.get("expected_sha256")
    if mode == "append" or (mode == "reference" and expected is not None):
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise ValueError("provide the SHA-256 from the reviewed case original")
    if port is not None:
        if port.project_id != checkpoint.project_id or port.issue_id != checkpoint.issue_id:
            raise ValueError("case publication requires the original Issue and project")
        if mode != "reference" and port.bank_id != bank:
            raise ValueError("case writes require the original Issue's bank")

    operation_id, _ = checkpoint.freeze(_CASE, key, case)
    target = {"bank_id": bank, "document_id": document}
    base = {**target, "operation_id": operation_id, "intent_key": key}
    previous = checkpoint.load(_CASE, key) or {}
    if previous.get("status") in ("confirmed", "already_covered"):
        if mode != "reference":
            checkpoint.release_document(bank, document, operation_id)
        return previous
    if port is None:
        return dict(base, status="queued")

    if mode != "reference":
        holder = checkpoint.reserve_document(bank, document, operation_id)
        if holder != operation_id:
            return dict(base, status="pending", reason="original_document_write_in_progress",
                        active_operation_id=holder)

    def done(status, document_result):
        result = dict(base, status=status, case_ref=target,
                      original_sha256=document_result["original_sha256"])
        checkpoint.save(_CASE, key, result)
        return result

    def operation_state():
        response = port.call("get_operation", {"bank_id": bank, "operation_id": operation_id})
        if (not isinstance(response, dict) or "error" in response or response.get("operation_id") != operation_id
                or response.get("bank_id", bank) != bank
                or response.get("document_id", document) != document
                or not isinstance(response.get("status"), str)):
            raise ValueError("case operation ID or scope not verified")
        return response.get("status")

    def reconcile(state):
        if state != "completed":
            if state in ("failed", "cancelled"):
                checkpoint.release_document(bank, document, operation_id)
            status = "needs_review" if state in ("failed", "cancelled") else "pending"
            return dict(base, status=status, operation_status=state)
        original = _read_document(port, target)
        if original is None or original["original_sha256"] != planned_digest:
            return dict(base, status="pending", reason="case_original_digest_unverified")
        return done("confirmed", original)

    planned_digest = previous.get("expected_original_sha256")
    try:
        if mode != "reference":
            state = operation_state()
            if state != "not_found":
                return reconcile(state)
        recalled = recall_cases(port, bank, f"{checkpoint.issue_id}\n{query}\n{source}")
        original = _read_document(port, target)
        if mode == "reference":
            if original is None:
                return dict(base, status="needs_review", reason="reference_document_missing")
            if expected is not None and original["original_sha256"] != expected:
                return dict(base, status="needs_review", reason="case_original_changed")
            return done("already_covered", original)
        if original is not None and addition in original["original_text"]:
            if planned_digest:
                # A previously attempted retain must be proven by its original operation.
                return dict(base, status="pending", reason="case_operation_unverified")
            return done("already_covered", original)
        if mode == "create":
            if original is not None:
                return dict(base, status="needs_review", reason="case_document_exists")
            recalled_ids = {item["document_id"] for item in recalled["case_refs"]}
            if recalled["results"] and (
                any(not isinstance(row, dict) or not isinstance(row.get("document_id"), str)
                    or not row["document_id"] for row in recalled["results"])
                or not recalled_ids.issubset(reviewed)
            ):
                return dict(base, status="needs_review", reason="case_recall_requires_review",
                            case_refs=recalled["case_refs"])
            full_text = addition
        else:
            if original is None or original["original_sha256"] != expected:
                return dict(base, status="needs_review", reason="case_original_changed")
            full_text = original["original_text"] + "\n\n" + addition
        planned_digest = _digest(full_text)
        checkpoint.save(_CASE, key, dict(base, status="pending", expected_original_sha256=planned_digest))
        receipt = port.call("retain", dict(
            target, expected_sha256=expected, addition=addition, source_ref=source, operation_id=operation_id,
        ))
        if isinstance(receipt, dict) and receipt.get("status") == "already_covered":
            # The restricted service may see the same addition from an intervening writer.
            current = _read_document(port, target)
            if (receipt.get("bank_id") == bank and receipt.get("document_id") == document
                    and current is not None and addition in current["original_text"]
                    and current["original_sha256"] == receipt.get("content_sha256")):
                return done("already_covered", current)
            return dict(base, status="pending", reason="covered_case_readback_unverified")
        return reconcile(operation_state())
    except (OSError, ValueError) as exc:
        return dict(base, status="pending", reason=type(exc).__name__)
    finally:
        # Once retain might have reached the bank, keep this slot across restarts
        # until the original operation is terminal and its document is verified.
        if mode != "reference":
            saved = checkpoint.load(_CASE, key) or {}
            if not saved.get("expected_original_sha256"):
                checkpoint.release_document(bank, document, operation_id)
