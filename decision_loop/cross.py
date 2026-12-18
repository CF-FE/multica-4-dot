"""Task-native delivery only. No Mailbox, shared execution credentials or shell commands."""
from hashlib import sha256
from functools import partial
import json
import re
from uuid import UUID, uuid5, NAMESPACE_URL

from .checkpoint import canonical
from .receipt import NativeReceiptError, _uuid
from .cross_return import send_result, read_route, receive
from .resume import execute_once

MARK = "NATIVE-HANDOFF/1 "
VOICE = {"recording.produce", "recording.rework"}
FIELDS = {
    "cover.claim":{"source","dispatch","release"},
    "cover.adopt":{"episode","version","comment","asset","previous_index"},
    **{a:{"issue","slot","release","dispatch","window","owner_run","claim_execution","claim_scope",
          "claim_review","claim_review_sha","claim_candidate","claim_purpose"} for a in VOICE},
}


def need(condition):
    if not condition:
        raise NativeReceiptError("native handoff scope, route or evidence changed")


def claim_plan(inputs):
    return dict(action="recording.claim", intent=inputs["claim_execution"],
                **{k: inputs["claim_"+k] for k in ("scope","review","review_sha","candidate","purpose")})


def inspect(rt, client, plan, *, completed=False):
    task, token = client.native_identity()
    ctx,cp=rt.context,rt.checkpoint
    need(task==ctx.run_id)
    row=client.request(token,dict(mode="route_check",task=task,scope=plan["scope"],execution=plan["intent"]))
    actor=row["actor"]
    need((actor["workspace"],actor["project"],actor["issue"],actor["agent"],actor["task"])==
         (cp.workspace_id,cp.project_id,cp.issue_id,ctx.agent_id,task))
    need(actor["lead"]!=actor["specialist"] and ctx.agent_id in (actor["lead"],actor["specialist"]))
    need(row["execution"]==plan["intent"] and all(row[k]==plan[k] for k in ("action","scope","candidate")))
    if completed:
        need(row["status"]=="writer_returned")
    else:
        need(all(row[k]==plan[k] for k in ("review","review_sha","purpose")))
    return row


def coordinates(plan, request, actor):
    need(request["author_type"]=="member" and request["revision"]==1 and not request.get("deleted_at"))
    return dict(request=request["id"], requester_type="member", requester=request["author_id"],
                lead=actor["lead"],specialist=actor["specialist"],execution=plan["intent"],
                **{k:plan[k] for k in ("action","scope","candidate")})


def message(route, link, inputs, prior):
    fields=FIELDS[route["action"]]
    need(set(inputs)==fields and all((k=="previous_index" and v is None) or
         isinstance(v,str) and re.fullmatch("[a-zA-Z0-9._-]{1,160}",v) for k,v in inputs.items()))
    need(set(link)=={"prior","prior_kind","reply"} and link["prior_kind"] in ("choice","feedback"))
    fields={x+"_"+y for x in ("question","answer") for y in ("id","revision","sha")}
    for part in [link["prior"],link["reply"]]:
        need(set(part)==fields and all(_uuid(part[x+"_id"]) and re.fullmatch("[0-9a-f]{64}",part[x+"_sha"])
             and type(part[x+"_revision"]) is int and part[x+"_revision"]>0 for x in ("question","answer")))
    need(_uuid(prior) and _uuid(route["specialist"]) and _uuid(route["requester"]))
    return ("[@执行岗](mention://agent/"+route["specialist"]+") 请在本机原生 Run 执行 continuation --delegated --issue 原卡 --checkpoint 原执行号，"
            "核实原号并交还负责人。禁止另派、代签或借用令牌。\n"+MARK+
            canonical(dict(route=route,link=link,inputs=inputs,prior=prior)))


def delegate(rt,client,plan,link,inputs,recheck):
    ctx,cp,api=rt.context,rt.checkpoint,rt.native
    need(ctx.parent_id==link["reply"]["answer_id"] and plan["specialist"]!=ctx.agent_id)
    row=inspect(rt,client,plan)
    actor=row["actor"]
    need((actor["lead"],actor["specialist"])==(ctx.agent_id,plan["specialist"]))
    def lookup():
        rows=api.comments(ctx)
        request,=[x for x in rows if x["id"]==ctx.parent_id]
        route=coordinates(plan,request,actor)
        body=message(route,link,inputs,plan["prior"])
        previous=[x for x in rows if x.get("author_id")==ctx.agent_id and
                  MARK in x.get("content","") and plan["intent"] in x["content"]]
        if previous:
            note,=previous
            need(note["content"]==body and note["parent_id"]==ctx.parent_id and
                 note["revision"]==1 and not note.get("deleted_at"))
            return note["id"],body
        return None,body
    dispatch,body=lookup()
    key=str(uuid5(NAMESPACE_URL,canonical([cp.workspace_id,cp.issue_id,plan["intent"],MARK])))
    cp.freeze("native-dispatch",key,dict(sha=sha256(body.encode()).hexdigest()))
    if not dispatch:
        if row["status"]!="eligible":
            return dict(status=row["status"],execution=plan["intent"])
        if plan["action"] in VOICE:
            claim=inspect(rt,client,claim_plan(inputs))
            need(claim["actor"]==actor and claim["status"]=="eligible")
        active=api._json("issue","runs",ctx.issue_id,"--active",expect=list)
        if any(x.get("agent_id")==actor["specialist"] for x in active):
            return dict(status="in_flight",execution=plan["intent"])
        recheck(plan["scope"],plan["intent"])
        need(inspect(rt,client,plan)==row)
        if cp.claim("native-dispatch",key):
            try:
                api.add_comment(ctx,key,body)
            except (NativeReceiptError,OSError):
                pass  # same key, only reconcile
        dispatch,_=lookup()
    return dict(status="delegated" if dispatch else "pending",dispatch=dispatch,execution=plan["intent"])


def checked_dispatch(rt,client,classify):
    from .reply import _verified, plan_question, inputs_hash
    ctx,cp,api=rt.context,rt.checkpoint,rt.native
    need(ctx==api.bind(cp))
    rows={x["id"]:x for x in api.comments(ctx)}
    note=rows[ctx.parent_id]
    data=json.loads(note["content"].partition("\n"+MARK)[2])
    route,link,inputs=data["route"],data["link"],data["inputs"]
    need(note["content"]==message(route,link,inputs,data["prior"]) and note["author_type"]=="agent"
         and note["author_id"]==route["lead"] and note["parent_id"]==route["request"]
         and note["revision"]==1 and not note.get("deleted_at") and note["type"]=="comment")
    runs=api.runs(ctx)
    origin,=[r for r in runs if r["id"]==note["source_task_id"]]
    own,=[r for r in runs if r["id"]==ctx.run_id]
    att=own.get("attribution") or {}
    need(origin["trigger_comment_id"]==route["request"] and origin["agent_id"]==route["lead"]
         and origin["status"] in ("running","completed") and own["trigger_comment_id"]==note["id"]
         and own["agent_id"]==ctx.agent_id==route["specialist"] and own["status"]=="running"
         and att.get("precise") is True and att.get("source")=="delegation"
         and att.get("delegated_from_task_id")==origin["id"]
         and att.get("evidence",{}).get("ref_id")==note["id"])
    _, prior=_verified(cp,link["prior_kind"],link["prior"],classify)
    _, current=_verified(cp,"continuation",link["reply"],classify)
    for r in (prior,current):
        need(r["source"]=="native" and r["question_author"]==route["lead"] and r["task"]==ctx.run_id)
    need(current["question_parent_id"]==prior["answer_id"] and current["answer_id"]==route["request"]
         and current["question_revision"]==1 and (current["intent"]=="yes" or
         current["intent"]=="conditional" and current.get("condition")=="verify_first"))
    plan=current["next_step"]
    question=plan_question(dict(prior,operation_id=data["prior"]),plan)
    need(sha256(question.encode()).hexdigest()==current["question_sha"] and
         inputs_hash(inputs)==plan["inputs_sha"] and plan["specialist"]==ctx.agent_id)
    info=inspect(rt,client,plan)
    need(coordinates(plan,rows[route["request"]],info["actor"])==route)
    return dict(route,dispatch=note["id"]),plan,inputs,info["status"]


def perform(rt,client,classify):
    route,plan,inputs,status=checked_dispatch(rt,client,classify)
    if status not in ("eligible","committed","writer_returned"):
        return dict(status=status,execution=route["execution"])
    def verify(scope,execution):
        current,frozen,local,state=checked_dispatch(rt,client,classify)
        need((current,frozen,local,state)==(route,plan,inputs,"eligible") or
             (current,frozen,local,state)==(route,plan,inputs,"pending"))
        if (scope,execution)!=(plan["scope"],plan["intent"]):
            claim=claim_plan(inputs)
            need((scope,execution)==(claim["scope"],claim["intent"]) and
                 inspect(rt,client,claim)["status"] in ("eligible","pending"))
    status,proof=execute_once(rt,client,plan,inputs,verify)
    if status!="completed":
        return dict(status=status,execution=route["execution"])
    inspect(rt,client,plan,completed=True)
    result=dict(status=status,proof=proof,**{k:route[k] for k in ("execution","action","scope","candidate")})
    return send_result(rt,route,result)


def collect(rt,client,result_id,review=None):
    route=read_route(rt,result_id)
    cp=rt.checkpoint
    key=str(uuid5(NAMESPACE_URL,canonical([cp.workspace_id,cp.issue_id,route["execution"],MARK])))
    dispatch,=[r for r in rt.native.comments(rt.context) if r["id"]==route["dispatch"]]
    frozen=cp.entry("native-dispatch",key)
    need(frozen and frozen["claimed"] and frozen["input"]==dict(sha=sha256(dispatch["content"].encode()).hexdigest()))
    original=json.loads(dispatch["content"].partition("\n"+MARK)[2])["route"]
    need(dict(original,dispatch=dispatch["id"])==route)
    info=inspect(rt,client,dict(route,intent=route["execution"]),completed=True)
    need(info["actor"]["lead"]==route["lead"] and info["actor"]["specialist"]==route["specialist"])
    return receive(rt,route,result_id,review=review)


def recheck_child(action,scope,execution):
    import guard_writer as client
    import reply_client
    from .runtime import resolve
    actor,_,_=client.resolve(action)
    rt=resolve("delegated",actor["issue"],"native-child")
    _,plan,_,state=checked_dispatch(rt,client,partial(reply_client.classify,include_plan=True))
    need((action,scope,execution)==(plan["action"],plan["scope"],plan["intent"])
         and state in ("eligible","pending","committed"))
    # The managed worker checks once more immediately after consume, before model invocation.
    if state=="committed":
        receipt=client.request(client.native_identity()[1],dict(mode="receipt",task=actor["task"],
                               scope=scope,execution=execution))
        need(receipt["status"]=="committed" and receipt["task"]==actor["task"] and
             receipt["execution"]==execution and receipt["scope"]==scope and receipt["action"]==action)
