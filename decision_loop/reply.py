"""Verify native replies and resume only a frozen, independently authorized next action."""
import argparse
import json
import re
import sqlite3
import sys
from uuid import UUID
from hashlib import sha256

from pathlib import Path

if __package__:
    from .runtime import resolve
    from .handoff import handoff, recover
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from decision_loop.runtime import resolve
    from decision_loop.handoff import handoff, recover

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


def record_reply(cp, kind, original, classify, *, read=False, verified=None):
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
        if verified is not None:
            verified.update(answer=result, prior=receipt)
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


ACTIONS = {"cover.claim":"封面排版领用", "recording.produce":"单槽领用与录音", "recording.rework":"单槽领用与返工", "artifact.freeze":"正式冻结", "episode.accept":"整集验收", "cover.adopt":"正式采用封面", "sample.adopt":"正式采用样板"}


def inputs_hash(inputs):
    return sha256(json.dumps(inputs, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode()).hexdigest()


def plan_question(prior, plan):
    """A plan narrows an existing grant. Never take command names from a reply."""
    external = isinstance(plan,dict) and plan.get("action") in ACTIONS
    cross = external and "specialist" in plan
    from decision_loop.cross import FIELDS
    if external and (cross and (plan["action"] not in FIELDS or str(UUID(plan["specialist"])) != plan["specialist"])
                     or not cross and plan["action"] in FIELDS and plan["action"]!="cover.adopt"):
        raise ValueError("wrong writer route")
    if not isinstance(plan, dict) or set(plan) != {
        "action", "scope", "candidate", "purpose", "intent", "review", "review_sha", "prior"
    } | ({"inputs_sha"} if external else set()) | ({"specialist"} if cross else set()) or not all(isinstance(x, str) for x in plan.values()):
        raise ValueError("expected a native qualification plan")
    if ((external and not re.fullmatch("[0-9a-f]{64}",plan["inputs_sha"]))
            or (not external and plan["action"] != "qualification.register") or plan["prior"] != prior["operation_id"]
            or not re.fullmatch("native_[0-9a-f]{32}", plan["scope"])
            or not re.fullmatch("[A-Za-z0-9_][A-Za-z0-9._-]{0,127}", plan["purpose"])
            or not all(re.fullmatch("[0-9a-f]{64}", plan[k]) for k in ("candidate", "review_sha"))
            or any(str(UUID(plan[k])) != plan[k] for k in ("intent", "review"))):
        raise ValueError("unexpected action or evidence")
    version = plan["candidate"]
    if prior["intent"] == "select" and prior["option"] == version:
        condition = "所选候选与版本一致"
    elif (prior["intent"] == "feedback" and prior.get("polarity") == "positive"
          and prior["question_sha"] == sha256(f"候选 {version} 的验收反馈如何？".encode()).hexdigest()):
        condition = "同版反馈全部正向"
    else:
        raise ValueError("prior condition unmet")
    title = ACTIONS.get(plan["action"], "资格登记")
    return (f"是否继续核对{condition}及独审，满足原许可后办理一次{title}并回报原卡？"
            + "\nCONTINUE/1 " + json.dumps(plan, sort_keys=True, separators=(",", ":")))


def continue_verified(rt, link, classify, registration, *, inputs=None):
    """Resume from the same native Run. Only frozen native routes may dispatch. No Mailbox writes."""
    cp = rt.checkpoint
    evidence = {}
    checked = record_reply(cp, "continuation", link, classify, verified=evidence)
    if checked.get("outcome") != "receipt_checked":
        return checked
    current = evidence["answer"]
    if "next_step" not in current:
        return checked
    prior = evidence["prior"]
    plan = current["next_step"]
    if (prior.get("status") != "verified" or current.get("task") != rt.context.run_id
            or sha256(plan_question(prior, plan).encode()).hexdigest() != checked["question_sha"]):
        raise ValueError("unverified continuation")
    # Stable across shifts. A member edit cannot turn an earlier check-only
    # question into a new write or repurpose an already reviewed action.
    if current["question_revision"] != 1:
        raise ValueError("changed next action")
    scope = plan["scope"]
    business = dict(operation_id=plan["intent"], resource=scope, version=plan["candidate"])
    external = plan["action"] in ACTIONS
    execution = plan["intent"] if external else registration.client.operation(plan["action"], business, cp.project_id)
    parent = link["reply"]["answer_id"]
    if plan["action"] == "artifact.freeze":
        # The official freeze must be posted under its pre-authorized thread.
        parent = inputs.get("parent") if isinstance(inputs,dict) else None
    if not parent or rt.context.parent_id != parent:
        raise ValueError("return thread differs from native request")
    args = [plan["candidate"], plan["purpose"], "--intent", plan["intent"]]

    from decision_loop.handoff import check_route
    check_route(rt, parent)

    def recheck(bound_scope, bound_execution):
        if ((bound_scope, bound_execution) != (scope, execution) or rt.native.bind(cp) != rt.context
                or record_reply(cp, "continuation", link, classify, read=True) != dict(checked, status="verified")):
            raise ValueError("continuation changed")

    if external:
        if not isinstance(inputs,dict) or inputs_hash(inputs) != plan["inputs_sha"]:
            raise ValueError("local inputs differ from frozen action")
        if "specialist" in plan:
            from decision_loop.cross import delegate
            return delegate(rt,registration.client,plan,link,inputs,recheck)
        from decision_loop.resume import execute_once
        status, proof = execute_once(rt, registration.client, plan, inputs, recheck)
        if status != "completed":
            return dict(checked, outcome=status, execution=execution)
        return deliver(rt, checked, plan, execution, status, proof)
    try:
        result = registration.run(["register", *args, "--review", plan["review"], plan["review_sha"]],
                                  recheck=recheck)
    except (TimeoutError, ConnectionError):
        # Never retry the write after an ambiguous response.
        result = registration.run(["receipt", *args])
    if result.get("status") != "registered":
        return dict(checked, outcome="held", execution=execution, registration=result.get("status","unknown"))
    if (result["scope"] != scope or result["execution"] != execution or result["action"] != plan["action"]
            or result["refs"] != [plan["review"]] or rt.native.bind(cp) != rt.context):
        raise ValueError("receipt mismatch")
    return deliver(rt, checked, plan, execution, "registered",
                   inputs_hash([scope,execution,result["refs"],result["version"]]))


def deliver(rt, checked, plan, execution, status, proof):
    result = dict(action=plan["action"], execution=execution, status=status,
                  scope=plan["scope"], candidate=plan["candidate"], proof=proof)
    return dict(checked, outcome=status, execution=execution, handoff=handoff(rt,result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=(*INTENTS, "continuation"))
    parser.add_argument("--issue", required=True)
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--plan", action="store_true", help="Print a continuation question only")
    parser.add_argument("--read", action="store_true", help="revalidate an existing checkpoint reply")
    parser.add_argument("--recover", type=UUID, help="Reconcile native handoff only, never run a writer")
    parser.add_argument("--review", action="store_true", help="Lead verdict on stdin, with --recover or --receive")
    parser.add_argument("--delegated",action="store_true",help="Process this Run's native specialist dispatch")
    parser.add_argument("--receive",type=UUID,help="Verify specialist result and return the current lead verdict")
    args = parser.parse_args()
    if args.delegated or args.receive:
        if args.kind!="continuation" or args.read or args.plan or args.recover or (args.delegated and (args.review or args.receive)):
            parser.error("invalid delegated continuation")
    elif args.review and not args.recover:
        parser.error("review requires a native result")
    if args.recover and (args.kind!="continuation" or args.plan or args.read):
        parser.error("recovery requires continuation without --plan or --read")
    try:
        if __package__:
            from authorization.reply_client import classify
        else:
            from reply_client import classify
        rt = resolve("delegated" if args.delegated else args.kind, args.issue, args.checkpoint)
        if args.delegated or args.receive:
            from decision_loop.cross import perform,collect
            from functools import partial
            if __package__:
                from authorization import guard_writer
            else:
                import guard_writer
            result = (perform(rt,guard_writer,partial(classify,include_plan=True)) if args.delegated else
                      collect(rt,guard_writer,str(args.receive),json.load(sys.stdin) if args.review else None))
            print(json.dumps(result))
            return 0
        if args.recover:
            verdict = json.load(sys.stdin) if args.review else None
            print(json.dumps(recover(rt,str(args.recover),review=verdict)))
            return 0
        data = json.load(sys.stdin)
        inputs = data.pop("inputs",None) if args.kind=="continuation" else None
        if args.plan:
            if args.kind != "continuation" or args.read or data["prior_kind"] not in INTENTS:
                raise ValueError("invalid question request")
            prior = record_reply(rt.checkpoint, data["prior_kind"], data["prior"], classify, read=True)
            if prior["status"] != "verified":
                raise ValueError("unconfirmed prerequisite")
            if data["plan"]["action"] in ACTIONS:
                if not isinstance(inputs, dict):
                    raise ValueError("local writer inputs required")
                data["plan"]["inputs_sha"] = inputs_hash(inputs)
            print(plan_question(prior, data["plan"]))
            return 0
        if args.kind == "continuation" and not args.read:
            if __package__:
                from authorization import native_qualification
            else:
                import native_qualification
            from functools import partial
            result = continue_verified(rt, data, partial(classify, include_plan=True), native_qualification, inputs=inputs)
        else:
            result = record_reply(rt.checkpoint, args.kind, data, classify, read=args.read)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, sqlite3.Error, ImportError):
        print(json.dumps({"status": "unverified", "execution_authorized": False}))
        return 2
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
