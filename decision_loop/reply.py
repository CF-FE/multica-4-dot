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


def _verified(cp, kind, original, classify):
    fields = {f"{side}_{field}" for side in ("question", "answer") for field in ("id", "revision", "sha")}
    if kind not in (*INTENTS, "continuation") or not isinstance(original, dict) or set(original) != fields:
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
    return expected, result


def record_reply(cp, kind, original, classify, *, read=False):
    if kind == "continuation":
        if not isinstance(original, dict) or set(original) != {"reply", "prior", "prior_kind"}:
            raise ValueError("expected one linked prior reply")
        prior_kind, prior = original["prior_kind"], original["prior"]
        if prior_kind not in INTENTS or not isinstance(prior, dict):
            raise ValueError("only a prior selection or feedback record can be checked")
        original = original["reply"]
    expected, result = _verified(cp, kind, original, classify)
    option = result.get("option")
    details = {}
    intent = result.get("intent")
    hold = {"status": "needs_review", "execution_authorized": False}
    if result.get("source") != "native":
        return hold
    if kind == "continuation":
        if (not result.get("question_parent_id") or result["question_parent_id"] != prior.get("answer_id")
                or not (intent == "yes" or (intent == "conditional" and result.get("condition") == "verify_first"))):
            return hold
        # This checkpoint can only reconcile the linked evidence, never start a writer.
        receipt = record_reply(cp, prior_kind, prior, classify, read=True)
        if receipt["status"] != "verified" or classify(kind, original["answer_id"]) != result:
            return hold
        details.update(prior_operation=receipt["operation_id"], condition=result.get("condition"),
                       outcome="receipt_checked")
    elif kind == "feedback":
        polarity = result.get("polarity")
        aspects = result.get("aspects")
        if polarity not in {"positive", "negative", "mixed", "conditional"} or not isinstance(aspects, list) or not aspects:
            return hold
        if not all(isinstance(a, dict) and set(a) == {"text", "polarity"}
                   and isinstance(a["text"], str) and a["text"].strip()
                   and a["polarity"] in {"positive", "negative", "conditional"} for a in aspects):
            return hold
        details.update(polarity=polarity, aspects=aspects)
    if ((kind in INTENTS and intent != INTENTS[kind])
            or (kind == "choice" and (not isinstance(option, str) or not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._:-]{0,127}|方案[一二三四五六七八九十1-9]", option)))
            or (kind != "choice" and option is not None)):
        return {"status": "needs_review", "execution_authorized": False}
    # Reclassification precedes every replay. Conflicts cannot overwrite a prior choice.
    event = dict(expected, source="native", intent=intent, option=option, execution_authorized=False, **details)
    key = original["question_id"] if kind == "choice" else original["answer_id"]
    qr, ar = original["question_revision"], original["answer_revision"]
    if (qr, ar) != (1, 1):
        key += f"/q{qr}/a{ar}"
    if read:
        prior = cp.entry("reply-" + kind, key)
        if not prior or prior["input"] != event:
            raise ValueError("missing or changed reply")
        return dict(event, status="verified", operation_id=prior["operation_id"])
    operation, saved = cp.freeze("reply-" + kind, key, event)
    return dict(saved, status="recorded", operation_id=operation)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=(*INTENTS, "continuation"))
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
