"""Record native reply evidence in the current lead's checkpoint, without applying it."""
import argparse
import json
import re
import sqlite3
import sys
from uuid import UUID

from pathlib import Path

if __package__:
    from .runtime import resolve
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from decision_loop.runtime import resolve

INTENTS = {"choice": "select", "feedback": "feedback"}


def record_reply(cp, kind, original, classify, *, read=False):
    fields = {f"{side}_{field}" for side in ("question", "answer") for field in ("id", "revision", "sha")}
    if kind not in INTENTS or not isinstance(original, dict) or set(original) != fields:
        raise ValueError("expected original question and answer references")
    for side in ("question", "answer"):
        identifier = original[side + "_id"]
        rev = original[side + "_revision"]
        sha = original[side + "_sha"]
        if (not isinstance(identifier, str) or str(UUID(identifier)) != identifier
                or type(rev) is not int or rev < 1 or not isinstance(sha, str)
                or not re.fullmatch("[0-9a-f]{64}", sha)):
            raise ValueError("invalid original reference")
    if original["question_id"] == original["answer_id"]:
        raise ValueError("original answer required")
    result = classify(kind, original["answer_id"])
    agent = cp.caller_scope.removeprefix("multica-agent-")
    if cp.caller_scope != "multica-agent-" + agent or str(UUID(agent)) != agent:
        raise ValueError("missing native lead")
    expected = dict(original, agent=agent, workspace=cp.workspace_id, project=cp.project_id, issue=cp.issue_id)
    if isinstance(result, dict) and result.get("kind",kind) != kind:
        raise ValueError("different question kind")
    if (not isinstance(result, dict) or result.get("execution_authorized") is not False
            or any(type(result.get(k)) is not type(v) or result[k] != v for k, v in expected.items())):
        raise ValueError("unverified original reply")
    option = result.get("option")
    if (result.get("source") != "native" or result.get("intent") != INTENTS[kind]
            or (kind == "choice" and (not isinstance(option, str) or not re.fullmatch("[A-Z]|方案[一二三四五六七八九十1-9]", option)))
            or (kind == "feedback" and option is not None)):
        return {"status": "needs_review", "execution_authorized": False}
    # Reclassification precedes every replay. Conflicts cannot overwrite a prior choice.
    event = dict(expected, source="native", intent=INTENTS[kind], option=option, execution_authorized=False)
    key = original["question_id"] if kind == "choice" else original["answer_id"]
    if read:
        prior = cp.entry("reply-" + kind, key)
        if not prior or prior["input"] != event:
            raise ValueError("missing or changed reply")
        return dict(event, status="verified", operation_id=prior["operation_id"])
    operation, saved = cp.freeze("reply-" + kind, key, event)
    return dict(saved, status="recorded", operation_id=operation)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=INTENTS)
    parser.add_argument("--issue", required=True)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--read", action="store_true", help="revalidate an existing checkpoint reply")
    args = parser.parse_args()
    try:
        if __package__:
            from authorization.reply_client import classify
        else:
            from reply_client import classify
        rt = resolve(args.kind, args.issue, args.checkpoint)
        result = record_reply(rt.checkpoint, args.kind, json.load(sys.stdin), classify, read=args.read)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, sqlite3.Error, ImportError):
        print(json.dumps({"status": "unverified", "execution_authorized": False}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
