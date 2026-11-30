"""Common JSON entry point for the original Multica Run."""
import argparse
import asyncio
import json
import os
import sqlite3
import sys

from .checkpoint import label
from .decision import DecisionServiceREST, query_feedback
from .feedback import DecisionFeedbackPort, record_feedback
from .knowledge import with_knowledge_session
from .runtime import resolve
from .workflow import apply_route, choose, flush_feedback, report_result


def execute(args, data):
    if not isinstance(data, dict):
        raise ValueError("stdin must contain one JSON object")
    rt = resolve(args.operation, args.issue, args.checkpoint)
    op = args.operation
    if op in ("case", "case-recall", "case-read"):
        return asyncio.run(with_knowledge_session(rt, op, data))
    if op == "report" and not data.get("decision_id"):
        return report_result(rt, data)
    url = rt.settings.get("decision_service_url")
    mcp_url = rt.settings.get("decision_mcp_url")
    token = os.environ.get("DECISION_AGENT_TOKEN")
    timeout = 3 if op in ("apply", "report", "revise") else 45
    service = None
    try:
        if url and mcp_url:
            raise ValueError("configure one Decision Service transport for the original role")
        if token and mcp_url:
            from .mcp_decision import DecisionServiceMCP
            service = DecisionServiceMCP(mcp_url, token, caller_scope=rt.checkpoint.caller_scope, timeout=timeout)
        elif token and url:
            service = DecisionServiceREST(url, token, caller_scope=rt.checkpoint.caller_scope, timeout=timeout)
    except ValueError:
        if op not in ("apply", "report", "revise"):
            raise
        # An invalid feedback transport leaves the event queued; the native
        # business receipt still belongs to its own authenticated Issue path.
    port = DecisionFeedbackPort(rt.checkpoint.caller_scope, service.call) if service else None
    if op == "apply":
        return apply_route(rt, data, port)
    if op == "report":
        return report_result(rt, data, port)
    if op == "revise":
        if data.get("kind") != "correction" and data.get("revision", 0) <= 1:
            raise ValueError("revise takes a correction or later observed revision")
        return record_feedback(rt.checkpoint, data, port)

    if op == "choose":
        return choose(rt, service, data["request"], fixed_candidate=data.get("fixed_candidate"))
    if op == "decision":
        return query_feedback(rt.checkpoint, service, **data)
    return flush_feedback(rt, service)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("operation", choices=["choose", "decision", "apply", "report", "flush", "revise",
                                          "case-recall", "case-read", "case"])
    ap.add_argument("--issue", required=True, help="original Multica Issue UUID or identifier")
    ap.add_argument("--checkpoint", required=True, help="stable business checkpoint across Runs")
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


if __name__ == "__main__":
    sys.exit(main())
