"""Native binding and qualification registration. No approval, comment posting or external production."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_writer as client
from hashlib import sha256
import policy
import reply_client

ACTION = "qualification.register"


def run(argv, *, recheck=None):
    if argv[:1]==["stop-receipt"]:
        parser=argparse.ArgumentParser(description="Read a native pause or withdrawal receipt")
        parser.add_argument("answer_id",type=UUID)
        answer_id=str(parser.parse_args(argv[1:]).answer_id)
        task, token=client.native_identity()
        return client.request(token,dict(mode="stop_receipt",task=task,answer_id=answer_id))
    if argv[:1]==["intent"]:
        lookup=argparse.ArgumentParser(description="Advisory reply classification. No Guard writes.")
        lookup.add_argument("kind", choices=("approval","choice","adoption","feedback","stop","continuation"))
        lookup.add_argument("answer_id")
        item=lookup.parse_args(argv[1:])
        return reply_client.classify(item.kind,item.answer_id)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode", choices=("question", "bind", "register", "receipt"))
    parser.add_argument("candidate", help="immutable SHA256")
    parser.add_argument("purpose", help="specific purpose code")
    parser.add_argument("--terms", nargs=4, metavar=("REVIEWER", "USES", "FROM_UTC", "UNTIL_UTC_OR_NULL"))
    parser.add_argument("--review", nargs=2, metavar=("COMMENT", "SHA256"))
    parser.add_argument("--intent", help="original stable business request ID")
    parser.add_argument("--action", default=ACTION, choices=[ACTION]+[k for k,v in policy.ACTIONS.items() if v.adapter=="external_effect"])
    parser.add_argument("--subjects", type=Path, help="non-sensitive operation list, candidate must be auto")
    parser.add_argument("--option-b", action="store_true", help="single sample or cover adoption only")
    a = parser.parse_args(argv)
    if ((a.action != ACTION) != bool(a.subjects) or a.subjects and (a.candidate!="auto" or a.mode=="register")
            or a.option_b and (a.action not in ("sample.adopt","cover.adopt") or a.mode!="question")):
        parser.error("use the actual resource writer for external actions")
    if (not a.subjects and not re.fullmatch("[a-f0-9]{64}", a.candidate) or not re.fullmatch("[A-Za-z0-9._-]{1,128}", a.purpose)
            or bool(a.terms) != (a.mode == "question") or bool(a.review) != (a.mode == "register")
            or bool(a.intent) != (a.mode in ("register", "receipt"))):
        parser.error("invalid arguments for mode")
    actor, token, rules = client.resolve(a.action)
    extra = {}
    if a.subjects:
        subjects = json.loads(a.subjects.read_bytes())
        if not isinstance(subjects,list) or not 1<=len(subjects)<=64 or a.option_b and len(subjects)!=1:
            parser.error("invalid operation list")
        for subject in subjects:
            if any(subject.get(k+"_id", actor[k])!=actor[k] for k in ("workspace","project","issue")):
                parser.error("wrong scope")
        ids = sorted(client.operation(a.action,s,actor["project"]) for s in subjects)
        if len(set(ids))!=len(ids):
            parser.error("duplicate operation")
        a.candidate = sha256(client.canonical(ids)).hexdigest()
        extra = dict(subjects=subjects, executions=ids)
        if a.option_b:
            extra["option_label"]="B"
    target = dict(action=a.action, candidate=a.candidate, purpose=a.purpose)
    task = actor["task"]
    if a.terms:
        reviewer, uses, start, end = a.terms
        if str(UUID(reviewer)) != reviewer or reviewer == actor["agent"] or not re.fullmatch("[1-9][0-9]{0,8}", uses):
            parser.error("invalid reviewer or limit")
        for value in [start] + ([] if end == "null" else [end]):
            datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
        if end != "null" and start >= end:
            parser.error("invalid interval")
        coordinates = {k:actor[k] for k in ("workspace", "project", "issue", "agent")}
        if a.subjects and int(uses)>len(ids):
            parser.error("more uses than operations")
        data = dict(**coordinates, **target, **extra, reviewer=reviewer, max_uses=int(uses),
                    valid_from=start, valid_until=None if end == "null" else end)
        return "是否同意以下限定授权？\nAUTHZ-REQUEST/1 " + client.canonical(data).decode()
    if a.mode == "bind":
        result = client.request(token, dict(mode="bind_source", task=task, **target))
        if result.get("intent")=="unclear":
            result["diagnostic"]=reply_client.classify("adoption" if a.action in ("sample.adopt","cover.adopt") else "approval",
                                                        result["answer_id"],parent=result["question_id"])
        return result
    matches = [r for r in rules if r["id"].startswith("native_") and all(r[k] == v for k,v in target.items())]
    if len(matches) != 1:
        raise PermissionError("no unique native binding")
    scope = matches[0]["id"]
    execution = client.operation(ACTION, dict(operation_id=a.intent, resource=scope, version=a.candidate), actor["project"])
    if a.subjects:
        if a.intent not in ids:
            parser.error("supply the original writer execution UUID as intent")
        execution = a.intent
    req = dict(task=task, scope=scope, execution=execution)
    def receipt():
        result = client.request(token, dict(req, mode="receipt"))
        if any(result[k] != v for k,v in dict(scope=scope, execution=execution, action=a.action, decision=scope).items()):
            raise PermissionError("receipt mismatch")
        return result
    prior = receipt()
    if a.mode == "receipt" or prior["status"] not in ("not_registered", "expired"):
        return prior
    comment, sha = a.review
    proof = dict(review=dict(id=comment, revision=1, sha=sha))
    body = dict(req, references=proof, version=None, ticket=None)
    for mode, expected in (("prepare","prepared"), ("consume","registered")):
        # A prepared ticket binds the issue journal. Revalidate the linked evidence
        # before consumption; subsequent edits invalidate the server-side stamp.
        if recheck is not None:
            recheck(scope, execution)
        answer = client.request(token, dict(body, mode=mode))
        if answer.get("result") != expected:
            return dict(status="blocked", execution=execution, reasons=answer.get("reasons", []))
        if any(answer[k] != v for k,v in dict(**target, scope=scope, execution=execution, decision=scope, mode=mode).items()):
            raise PermissionError("scope mismatch")
        body.update(version=answer["version"], ticket=answer["ticket"])
    return receipt()


if __name__ == "__main__":
    try:
        result = run(sys.argv[1:])
        if sys.argv[1] == "question":
            # The native request parser matches a literal LF. Bypass Windows
            # text translation and keep the exact bytes for redirected files.
            sys.stdout.buffer.write(result.encode("utf-8"))
        else:
            print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"{type(error).__name__}: unavailable or unverified. Reconcile by original intent before retry.")
