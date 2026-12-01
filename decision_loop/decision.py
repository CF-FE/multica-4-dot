"""Select a currently viable route and reconcile decisions under the original role."""

from hashlib import sha256
from http.client import HTTPException
import json
from typing import Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import uuid4

from .checkpoint import canonical


def _digest(value):
    return sha256(canonical(value).encode("utf-8")).hexdigest()


def _name(value):
    return isinstance(value, str) and bool(value.strip())


class DecisionServiceError(Exception):
    """A v1 error code or a transport-level failure without credential material."""

    def __init__(self, code, *, http_status=None, request_rejected=False):
        super().__init__(code)
        self.code = code
        self.http_status = http_status
        self.request_rejected = request_rejected


class DecisionService(Protocol):
    caller_scope: str

    def evaluate(self, payload: dict) -> dict: ...

    def get_decision(self, *, request_id: str | None = None,
                     decision_id: str | None = None) -> dict: ...


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DecisionServiceREST:
    """v1 REST using a bearer already bound to the original role by the runtime.

    base_url includes the gateway prefix, if any, and excludes /v1.
    """

    def __init__(self, base_url, bearer_token, *, caller_scope, timeout=120):
        target = urlsplit(base_url)
        local = target.hostname in ("localhost", "127.0.0.1", "::1")
        if ((target.scheme != "https" and not (target.scheme == "http" and local)) or not target.hostname
                or target.username is not None or target.query or target.fragment):
            raise ValueError("invalid Decision Service base URL")
        if not _name(caller_scope) or not _name(bearer_token) or any(
            char.isspace() for char in bearer_token
        ):
            raise ValueError("Decision Service role and bearer required")
        self.caller_scope = caller_scope
        self._base_url = base_url.rstrip("/")
        self._bearer_token = bearer_token
        self._timeout = timeout
        # Keep synthetic or local plain HTTP traffic on loopback, even with HTTP_PROXY set.
        self._opener = (
            build_opener(ProxyHandler({}), _NoRedirect())
            if target.scheme == "http" else build_opener(_NoRedirect())
        )

    def _request(self, path, payload=None):
        headers = {"Authorization": f"Bearer {self._bearer_token}", "Accept": "application/json"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = canonical(payload).encode("utf-8")
        request = Request(self._base_url + path, data=data, headers=headers)
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                result = json.load(response)
                canonical(result).encode("utf-8")
        except HTTPError as exc:
            with exc:
                try:
                    body = json.load(exc)
                except (ValueError, OSError, HTTPException):
                    body = {}
            error = body.get("error") if isinstance(body, dict) else None
            # A proxy's generic 404 does not establish Decision Service not_found.
            codes = {400: "invalid_request", 401: "unauthenticated", 403: "forbidden_scope",
                     404: "not_found", 422: "invalid_request", 503: "unavailable"}
            code = error.get("code") if isinstance(error, dict) else None
            if exc.code == 409 and code in (
                "input_conflict", "request_in_progress", "revision_conflict"
            ):
                raise DecisionServiceError(code, http_status=exc.code) from None
            expected = codes.get(exc.code)
            if expected and (exc.code != 404 or code == expected):
                raise DecisionServiceError(expected, http_status=exc.code,
                                           request_rejected=exc.code in (401, 403) and code == expected) from None
            raise DecisionServiceError("http_error", http_status=exc.code) from None
        except (URLError, OSError, HTTPException) as exc:
            reason = exc.reason if isinstance(exc, URLError) else exc
            code = "timeout" if isinstance(reason, TimeoutError) else "transport_error"
            raise DecisionServiceError(code) from None
        except ValueError:
            raise DecisionServiceError("invalid_response") from None
        if not isinstance(result, dict):
            raise DecisionServiceError("invalid_response")
        return result

    def evaluate(self, payload):
        return self._request("/v1/decisions/evaluate", payload)

    def get_decision(self, *, request_id=None, decision_id=None):
        if _name(request_id) and decision_id is None:
            return self._request("/v1/decisions?" + urlencode({"request_id": request_id}))
        if _name(decision_id) and decision_id not in (".", "..") and request_id is None:
            return self._request("/v1/decisions/" + quote(decision_id, safe=""))
        raise ValueError("provide one Decision Service identifier")

    def record_feedback(self, payload):
        return self._request("/v1/decision-feedback", payload)

    def call(self, tool, arguments):
        """Expose the decoded v1 tool shape to the feedback port."""
        if tool not in ("get_decision", "record_decision_feedback"):
            raise ValueError("unknown Decision Service feedback tool")
        try:
            if tool == "get_decision":
                return self.get_decision(**arguments)
            return self.record_feedback(arguments)
        except DecisionServiceError as exc:
            if exc.code in ("timeout", "transport_error", "invalid_response", "http_error"):
                raise OSError(exc.code) from None
            return {"error": {"code": exc.code}}


def _normalize(request, fixed_candidate):
    if not isinstance(request, dict) or request.keys() - {
        "question_key", "question", "context", "choices", "recall", "bank_ids",
    }:
        raise ValueError("invalid decision request fields")
    if not all(_name(request.get(key)) for key in ("question_key", "question")):
        raise ValueError("question_key and question are required")
    if not isinstance(request.get("context"), dict):
        raise ValueError("context must be an object")
    choices = request.get("choices")
    if not isinstance(choices, list) or len(choices) > 255:
        raise ValueError("choices must be an array of at most 255 candidates")

    candidate_ids = set()
    eligible_ids = set()
    for choice in choices:
        if (not isinstance(choice, dict) or choice.keys() - {
            "candidate_id", "description", "parameters", "metadata",
        } or not _name(choice.get("candidate_id")) or not _name(choice.get("description"))
                or not isinstance(choice.get("parameters"), dict)):
            raise ValueError("invalid decision candidate")
        candidate_id = choice["candidate_id"]
        if candidate_id in candidate_ids:
            raise ValueError("duplicate candidate ID")
        candidate_ids.add(candidate_id)
        metadata = choice.get("metadata")
        if metadata is not None and not isinstance(metadata, dict):
            raise ValueError("candidate metadata must be an object or null")
        executable = (metadata or {}).get("executable", True)
        if type(executable) is not bool:
            raise ValueError("candidate metadata.executable must be boolean")
        if executable:
            eligible_ids.add(candidate_id)

    if fixed_candidate is not None and (not _name(fixed_candidate) or fixed_candidate not in eligible_ids):
        raise ValueError("fixed_candidate must identify a currently eligible choice")
    recall = request.get("recall", "auto")
    if recall not in ("auto", "skip"):
        raise ValueError("recall must be auto or skip")
    banks = request.get("bank_ids")
    if banks is not None and (not isinstance(banks, list) or not all(map(_name, banks))
                              or len(set(banks)) != len(banks)):
        raise ValueError("bank_ids must contain distinct nonblank bank IDs")
    # Preserve candidate order and JSON value types in both the snapshot and v1 body.
    normalized = {
        "question": request["question"], "context": request["context"], "choices": choices,
        "recall": recall, "fixed_candidate": fixed_candidate,
    }
    if banks is not None:
        normalized["bank_ids"] = banks
    canonical(normalized).encode("utf-8")
    return normalized, eligible_ids


def _read(checkpoint, service, **lookup):
    if service is None:
        raise DecisionServiceError("service_unconfigured")
    if service.caller_scope != checkpoint.caller_scope:
        raise DecisionServiceError("caller_scope_mismatch")
    record = service.get_decision(**lookup)
    if not isinstance(record, dict):
        raise DecisionServiceError("invalid_response")
    subject = record.get("subject_ref")
    if (type(record.get("schema_version")) is not int or record["schema_version"] != 1
            or not _name(record.get("decision_id"))
            or not _name(record.get("request_id"))
            or any(record.get(field) != value for field, value in lookup.items())
            or record.get("project_id") != checkpoint.project_id
            or not isinstance(subject, dict)
            or subject.get("task_id") != checkpoint.issue_id
            or subject.get("unit_id") != checkpoint.checkpoint_id):
        raise DecisionServiceError("decision_binding_mismatch")
    return record


def _error_receipt(exc, *, submitted=False):
    code = exc.code
    if code in ("unauthenticated", "forbidden_scope", "caller_scope_mismatch"):
        status = "denied"
    elif code == "decision_binding_mismatch":
        status = "stale"
    elif code == "input_conflict":
        status = "conflict"
    elif code == "invalid_request":
        status = "rejected"
    elif code == "service_unconfigured":
        status = "unavailable"
    elif code == "request_in_progress":
        status = "processing"
    elif code == "not_found" and not submitted:
        status = "not_found"
    else:
        status = "unknown"
    return {"status": status, "reason_code": code, "http_status": exc.http_status}


def query_feedback(checkpoint, service: DecisionService, *, request_id=None, decision_id=None):
    """Read feedback revisions and coverage for one decision in this checkpoint."""
    if _name(request_id) and decision_id is None:
        lookup = {"request_id": request_id}
    elif _name(decision_id) and request_id is None:
        lookup = {"decision_id": decision_id}
    else:
        raise ValueError("provide one Decision Service identifier")
    try:
        record = _read(checkpoint, service, **lookup)
    except DecisionServiceError as exc:
        return {**lookup, **_error_receipt(exc)}
    feedback = record.get("feedback")
    coverage = record.get("coverage")
    if not isinstance(feedback, list) or not isinstance(coverage, dict):
        return {**lookup, **_error_receipt(DecisionServiceError("invalid_response"))}
    return {"status": "found", "request_id": record["request_id"],
            "decision_id": record["decision_id"], "record": record,
            "feedback": feedback, "coverage": coverage}


def decide(checkpoint, service: DecisionService | None, request, *, fixed_candidate=None, read_only=False) -> dict:
    """Use an immutable logical question, current context and already screened choices.

    question_key names the logical question within the checkpoint. Keep it stable
    when retrying. A new key is for a genuinely new question or separately recorded
    reconsideration with changed evidence. The caller attests to current business
    authority, prerequisites and in-flight exclusions in context and the choices.

    The checkpoint reserves one submission at a time. A structured access
    rejection permits another attempt under the original ID after v1 readback
    confirms absence. If the process stopped between reservation and
    transmission, an absent record remains unresolved.
    """
    current, eligible_ids = _normalize(request, fixed_candidate)
    question_key = request["question_key"]
    request_id, frozen = checkpoint.freeze("decision", question_key, current)
    base = {"request_id": request_id, "question_key": question_key}
    if canonical(frozen) != canonical(current):
        return {**base, "status": "conflict", "reason_code": "checkpoint_input_conflict"}

    choices = [choice for choice in frozen["choices"] if choice["candidate_id"] in eligible_ids]
    if not choices:
        return {**base, "status": "no_candidate", "reason_code": "no_eligible_candidates"}
    if fixed_candidate is not None or len(choices) == 1:
        selected = choices[0] if fixed_candidate is None else next(
            choice for choice in choices if choice["candidate_id"] == fixed_candidate
        )
        return {**base, "status": "direct", "candidate_id": selected["candidate_id"],
                "parameters": selected["parameters"],
                "reason_code": "fixed_rule" if fixed_candidate is not None else "single_candidate"}

    if service is None or service.caller_scope != checkpoint.caller_scope:
        code = "service_unconfigured" if service is None else "caller_scope_mismatch"
        return {**base, **_error_receipt(DecisionServiceError(code))}

    body = {
        "schema_version": 1, "kind": "choice", "request_id": request_id,
        "question": frozen["question"], "context": frozen["context"], "choices": choices,
        "project_id": checkpoint.project_id,
        "subject_ref": {
            "task_id": checkpoint.issue_id, "unit_id": checkpoint.checkpoint_id,
            "unit_id_source": "adapter",
        },
        "snapshot": {"state_digest": _digest(frozen), "candidate_digest": _digest(choices)},
        "recall": frozen["recall"], "expects_application": True,
    }
    if "bank_ids" in frozen:
        body["bank_ids"] = frozen["bank_ids"]

    record = None
    submitted = not read_only and checkpoint.claim_decision(question_key)
    submit_error = None
    saved = None if submitted else checkpoint.load("decision", question_key)
    if saved and "rejection_id" in saved:
        try:
            record = _read(checkpoint, service, request_id=request_id)
        except DecisionServiceError as exc:
            if exc.code != "not_found":
                return {**base, "source": "readback", **_error_receipt(exc, submitted=True)}
            submitted = not read_only and checkpoint.claim_decision(question_key, rejected_receipt=saved)
            if not submitted:
                if checkpoint.load("decision", question_key) == saved:
                    exc = DecisionServiceError(saved["submit_error_code"], http_status=saved["http_status"])
                return {**base, "source": "readback", **_error_receipt(exc, submitted=True)}

    source = "submitted" if submitted else "readback"
    if submitted:
        try:
            service.evaluate(body)
        except DecisionServiceError as exc:
            submit_error = exc
            if exc.code == "input_conflict":
                checkpoint.save("decision", question_key, {"submit_error_code": exc.code,
                                                            "http_status": exc.http_status})
            if exc.code in ("unauthenticated", "forbidden_scope", "invalid_request"):
                if exc.request_rejected:
                    checkpoint.save("decision", question_key, {"submit_error_code": exc.code,
                                    "http_status": exc.http_status, "rejection_id": str(uuid4())})
                return {**base, "source": source, **_error_receipt(exc)}
    elif saved and saved.get("submit_error_code") == "input_conflict":
        submit_error = DecisionServiceError("input_conflict", http_status=saved.get("http_status"))

    if record is None:
        try:
            record = _read(checkpoint, service, request_id=request_id)
        except DecisionServiceError as exc:
            # A missing record after the durable claim leaves submission unconfirmed.
            failure = _error_receipt(exc, submitted=True)
            if submit_error and submit_error.code in ("input_conflict", "request_in_progress"):
                failure = {**_error_receipt(submit_error), "read_error_code": exc.code}
            if submit_error:
                failure["submit_error_code"] = submit_error.code
            return {**base, "source": source, **failure}

    receipt = {**base, "source": source, "decision_id": record["decision_id"], "record": record}
    if submit_error:
        receipt["submit_error_code"] = submit_error.code
        if submit_error.code == "input_conflict":
            return {**receipt, **_error_receipt(submit_error)}
    return {**receipt, **_recommendation(record, body)}


def _recommendation(record, body):
    snapshot = body["snapshot"]
    if (record.get("subject_ref") != body["subject_ref"] or record.get("snapshot") != snapshot
            or record.get("candidate_digest") != snapshot["candidate_digest"]):
        return {"status": "stale", "reason_code": "decision_snapshot_mismatch"}

    status = record.get("status")
    if status == "processing":
        return {"status": "processing", "reason_code": "request_in_progress"}
    if status == "unknown":
        return {"status": "unknown", "reason_code": "decision_unknown"}
    if status != "complete":
        return {"status": "unknown", "reason_code": "invalid_response"}

    retrieval = record.get("retrieval")
    banks = retrieval.get("banks") if isinstance(retrieval, dict) else None
    if not isinstance(banks, list) or any(
        not isinstance(bank, dict) or not _name(bank.get("bank_id")) for bank in banks
    ):
        return {"status": "unknown", "reason_code": "invalid_retrieval_response"}
    resolved = [bank["bank_id"] for bank in banks]
    # v1 hashes the entire frozen request after service-side bank resolution.
    envelope = {"request": {**body, "bank_ids": resolved}, "preset": None, "bank_ids": resolved}
    if "bank_ids" in body:
        envelope["explicit_bank_ids"] = body["bank_ids"]
    if (("bank_ids" in body and resolved != body["bank_ids"])
            or ("bank_ids" not in body and body["recall"] == "skip" and resolved)
            or record.get("input_digest") != _digest(envelope)):
        return {"status": "stale", "reason_code": "decision_input_mismatch"}

    disposition = record.get("disposition")
    if disposition in ("abstain", "needs_review", "needs_replan", "unavailable"):
        return {"status": disposition, "reason_code": "no_suggested_candidate"}
    if disposition != "suggested":
        return {"status": "unknown", "reason_code": "invalid_response"}
    selected = next((choice for choice in body["choices"]
                     if choice["candidate_id"] == record.get("candidate_id")), None)
    answer = record.get("answer")
    if (selected is None or not isinstance(answer, dict) or answer.get("type") != "choice"
            or answer.get("choice") != selected["candidate_id"]
            or not isinstance(record.get("parameters"), dict)
            or canonical(record["parameters"]) != canonical(selected["parameters"])):
        return {"status": "stale", "reason_code": "selected_candidate_mismatch"}
    return {"status": "suggested", "candidate_id": selected["candidate_id"],
            "parameters": selected["parameters"]}
