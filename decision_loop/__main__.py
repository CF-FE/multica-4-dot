"""Common JSON entry point for the original Multica Run."""
import argparse
import asyncio
from functools import partial
import json
import os
import sqlite3
import sys
from time import monotonic

from .checkpoint import label
from .decision import DecisionServiceREST, query_feedback
from .feedback import DecisionFeedbackPort, record_feedback, retry_feedback
from .knowledge import with_knowledge_session
from .runtime import resolve
from .workflow import apply_route, choose, flush_feedback, flush_frozen_feedback, report_result


def foreground_feedback(transport, caller_scope):
    """Share one network budget across ledger reads, sends and confirmations."""
    deadline = None

    def remaining_seconds():
        nonlocal deadline
        now = monotonic()
        if deadline is None:
            deadline = now + 15
        return deadline - now

    def call(name, arguments):
        remaining = remaining_seconds()
        if remaining <= 0:
            raise TimeoutError()
        return transport(timeout=remaining).call(name, arguments)

    return DecisionFeedbackPort(caller_scope, call, remaining_seconds=remaining_seconds)


def execute(args, data):
    if not isinstance(data, dict):
        raise ValueError("stdin must contain one JSON object")
    rt = resolve(args.operation, args.issue, args.checkpoint)
    op = args.operation
    recovery_only = args.recovery_only
    if recovery_only and op in ("choose", "apply"):
        question = data.get("request") if op == "choose" else data
        if not isinstance(question, dict):
            raise ValueError("choose requires a request with the original question_key")
        key = label(question.get("question_key"), "question_key")
        if not rt.checkpoint.entry("decision", key):
            raise ValueError("no frozen legacy intent; start new work through the original project workflow")
    if op in ("case", "case-recall", "case-read"):
        return asyncio.run(with_knowledge_session(rt, op, data))
    if op == "report" and not data.get("decision_id"):
        return report_result(rt, data, existing_work_only=recovery_only)
    url = rt.settings.get("decision_service_url")
    mcp_url = rt.settings.get("decision_mcp_url")
    token = os.environ.get("DECISION_AGENT_TOKEN")
    transport = None
    service = None
    scope = rt.checkpoint.caller_scope
    try:
        if url and mcp_url:
            raise ValueError("configure one Decision Service transport for the original role")
        if token and mcp_url:
            from .mcp_decision import DecisionServiceMCP
            transport = partial(DecisionServiceMCP, mcp_url, token, caller_scope=scope)
        elif token and url:
            transport = partial(DecisionServiceREST, url, token, caller_scope=scope)
        if transport:
            service = transport(timeout=45)
    except ValueError:
        if op not in ("apply", "report", "revise"):
            raise
        # An invalid feedback transport leaves the event queued; the native
        # business receipt still belongs to its own authenticated Issue path.
    port = DecisionFeedbackPort(scope, service.call) if service else None
    if service and op in ("apply", "report", "revise"):
        port = foreground_feedback(transport, scope)
    if op == "apply":
        result = apply_route(rt, data, port)
    elif op == "report":
        # The native receipt and frozen event survive a disconnect. At this
        # business boundary, also reconcile an earlier unconfirmed adoption.
        result = report_result(rt, data, existing_work_only=recovery_only)
        event = result.get("feedback", {})
        if service and result["receipt"]["status"] == "posted" and event.get("event_id"):
            recovery = flush_frozen_feedback(rt.checkpoint, port)
            result["feedback_recovery"] = recovery
            result["feedback"] = retry_feedback(rt.checkpoint, event["event_id"], event["revision"])
    elif op == "revise":
        if data.get("kind") != "correction" and data.get("revision", 0) <= 1:
            raise ValueError("revise takes a correction or later observed revision")
        return record_feedback(rt.checkpoint, data, port, existing_event_only=recovery_only)
    elif op == "choose":
        return choose(rt, service, data["request"], fixed_candidate=data.get("fixed_candidate"))
    elif op == "decision":
        return query_feedback(rt.checkpoint, service, **data)
    else:
        if data:
            if set(data) != {"event_id", "revision"}:
                raise ValueError("flush takes {} or an existing event_id and revision")
            return retry_feedback(rt.checkpoint, data["event_id"], data["revision"], port)
        return flush_feedback(rt, service)

    feedback = result.get("feedback", {})
    if (feedback.get("status") in {"queued", "pending"}
            or result.get("feedback_recovery", {}).get("status") == "pending"):
        result["feedback_resume"] = {"operation": "flush", "issue": args.issue,
                                     "checkpoint": rt.checkpoint.checkpoint_id, "input": {}}
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("operation", choices=["choose", "decision", "apply", "report", "flush", "revise",
                                          "case-recall", "case-read", "case"])
    ap.add_argument("--issue", required=True, help="original Multica Issue UUID or identifier")
    ap.add_argument("--checkpoint", required=True, help="stable business checkpoint across Runs")
    ap.add_argument("--recovery-only", action="store_true", help="reconcile frozen legacy work without starting a decision or native write")
    args = ap.parse_args(argv)
    try:
        label(args.checkpoint, "checkpoint")
        raw = sys.stdin.buffer.read().decode("utf-8-sig")
        result = execute(args, json.loads(raw) if raw.strip() else {})
    except (KeyError, TypeError, ValueError, OSError, sqlite3.Error, ImportError) as exc:
        # CLI callers may forward stderr to the Issue. Never echo payloads, client
        # exceptions with credentials, or entire environment/configuration files.
        print(json.dumps({"status": "error", "error_type": type(exc).__name__,
                          "reason": str(exc) if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError)
                          else "verify original run, configuration and request fields"}, ensure_ascii=False))
        return 2
    sys.stdout.buffer.write((json.dumps(result, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
    return 0


def recovery_main():
    raise SystemExit(main(["--recovery-only", *sys.argv[1:]]))


if __name__ == "__main__":
    sys.exit(main())
