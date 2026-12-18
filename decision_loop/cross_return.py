"""Original native thread only. No writer calls or Mailbox operations."""
import json
import re
from uuid import NAMESPACE_URL, uuid5

from .checkpoint import canonical
from .runtime import _was_delivered
from .receipt import NativeReceiptError, _uuid

_RESULT = "SPECIALIST-RESULT/1"
_REVIEW = "LEAD-REVIEW/1"
_FINAL = "LEAD-RETURN/1"
_COORDS = ("execution", "scope", "action", "candidate")
_FIELDS = ("dispatch", "request", "lead", "specialist", "requester", "requester_type", *_COORDS)


def _require(ok):
    if not ok:
        raise NativeReceiptError("unverified native route, identity or receipt")


def _validate(route):
    _require(isinstance(route, dict) and set(route) == set(_FIELDS)
             and all(_uuid(route[k]) for k in (*_FIELDS[:5], "execution"))
             and route["requester_type"] in ("member", "agent")
             and route["specialist"] != route["lead"]
             and all(isinstance(v, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,160}", v)
                     for v in route.values()))


def _snapshot(rt, route, party, parent):
    _validate(route)
    cp, api, ctx = rt.checkpoint, rt.native, rt.context
    _require(ctx.agent_id == route[party] and api.bind(cp) == ctx)
    project = api._json("project", "get", cp.project_id, expect=dict)
    _require(project.get("id") == cp.project_id and project.get("workspace_id") == cp.workspace_id
             and project.get("lead_type") == "agent" and project.get("lead_id") == route["lead"]
             and not project.get("archived_at"))
    rows = {r["id"]: r for r in api.comments(ctx)}
    runs = {r["id"]: r for r in api.runs(ctx)}
    def delivered(run, expected):
        return (run["trigger_comment_id"] == expected or
                (party == "lead" and expected == parent and run["trigger_comment_id"] == route["request"]
                 and _was_delivered(rows.values(),parent,run,route["lead"])))
    _require(ctx.parent_id == parent or (party == "lead" and ctx.parent_id == route["request"]
             and ctx.run_id in runs and delivered(runs[ctx.run_id],parent)))
    def check(rid, author, trigger=None, kind="agent"):
        row = rows.get(rid)
        _require(row and row["issue_id"] == cp.issue_id and row.get("type") == "comment"
                 and row["author_type"] == kind and row["author_id"] == author
                 and row.get("revision") == 1 and not row.get("deleted_at"))
        if trigger is not None:
            run = runs.get(row.get("source_task_id"))
            _require(run and run["agent_id"] == author and delivered(run,trigger)
                     and row["parent_id"] == run["trigger_comment_id"])
        return row
    check(route["request"], route["requester"], kind=route["requester_type"])
    check(route["dispatch"], route["lead"], route["request"])
    return rows, check


def _result(route, result):
    _require(isinstance(result,dict) and set(result) == {*_COORDS,"proof","status"}
             and all(result[k] == route[k] for k in _COORDS)
             and result["status"] == "completed" and isinstance(result["proof"],str)
             and re.fullmatch("[0-9a-f]{64}",result["proof"]))
    return f"[@负责人](mention://agent/{route['lead']}) 请核收原号结果。\n{_RESULT} " + canonical(
        dict(route=route, result=result))


def _post(rt, route, marker, body, parent, party, required=()):
    """One durable claim, stable native key across checkpoints and lost responses."""
    cp, api, ctx = rt.checkpoint, rt.native, rt.context
    key = str(uuid5(NAMESPACE_URL,canonical([cp.workspace_id,cp.issue_id,marker,route["execution"]])))
    cp.freeze(marker,key,dict(body=body,parent=parent))
    for attempt in range(2):
        rows, check = _snapshot(rt,route,party,parent)
        for rid, author, source, text in required:
            _require(check(rid,author,source)["content"] == text)
        prior = cp.load(marker,key)
        found = [row for row in rows.values() if row["author_id"] == ctx.agent_id
                 and marker in row.get("content","") and route["execution"] in row["content"]]
        if found:
            _require(len(found)==1)
            item = check(found[0]["id"],ctx.agent_id,parent)
            _require(item["content"] == body and (not prior or prior["comment_id"] == item["id"]))
            cp.save(marker,key,dict(comment_id=item["id"]))
            return item["id"]
        if prior or attempt:
            return None
        try:
            active = []
            if party == "specialist":
                active = [run for run in api._json("issue","runs",ctx.issue_id,"--active",expect=list)
                          if run.get("agent_id") == route["lead"] and run.get("status") == "running"
                          and run.get("trigger_comment_id") == route["request"] and run.get("can_supplement")]
            if not cp.claim(marker,key):
                return None
            if len(active) == 1:
                api.add_comment(ctx,key,body,steer_run_id=active[0]["id"])
            else:
                api.add_comment(ctx,key,body)
        except (NativeReceiptError, OSError):
            continue  # Only the next authoritative read can settle this operation.


def send_result(rt, route, result):
    """Called only with actual effect evidence already verified by the specialist."""
    _validate(route)
    body = _result(route,result)
    rid = _post(rt,route,_RESULT,body,route["dispatch"],"specialist")
    return dict(status="awaiting_review" if rid else "pending",result_id=rid,execution=route["execution"])


def read_route(rt, result_id):
    rows = [r for r in rt.native.comments(rt.context) if r["id"] == result_id]
    _require(len(rows)==1)
    payload = json.loads(rows[0]["content"].partition("\n"+_RESULT+" ")[2])
    route = payload["route"]
    _,check = _snapshot(rt,route,"lead",result_id)
    _require(check(result_id,route["specialist"],route["dispatch"])["content"] ==
             _result(route,payload["result"]))
    return route


def receive(rt, route, result_id, *, review=None):
    """Verify specialist provenance, then publish only an explicit current lead verdict."""
    rows,check = _snapshot(rt,route,"lead",result_id)
    body = check(result_id,route["specialist"],route["dispatch"])["content"]
    result = json.loads(body.partition("\n"+_RESULT+" ")[2])["result"]
    _require(_result(route,result)==body)
    progress = dict(execution=route["execution"],result_id=result_id)
    previous = rt.checkpoint.entry("cross-verdict",route["execution"])
    if review is None:
        if not previous:
            return dict(progress,status="awaiting_review",result=result)
        review = previous["input"]
    _require(isinstance(review,dict) and set(review)=={"execution","scope","result_id","conclusion","missing","next"}
             and review["result_id"]==result_id and review["execution"]==route["execution"]
             and review["scope"]==route["scope"]
             and all(isinstance(v,str) and 0<len(v.strip())<=512 and "\0" not in v and "mention://" not in v.lower()
                     for v in review.values()))
    rt.checkpoint.freeze("cross-verdict",route["execution"],review)
    evidence = [(result_id,route["specialist"],route["dispatch"],body)]
    signed = "/note "+_REVIEW+" "+canonical(review)
    rid = _post(rt,route,_REVIEW,signed,result_id,"lead",evidence)
    if not rid:
        return dict(progress,status="pending")
    progress.update(review_id=rid)
    evidence.append((rid,route["lead"],result_id,signed))
    target = route["requester"]
    kind = route["requester_type"]
    mention = "/note" if kind=="agent" and target==route["lead"] else f"[@请求方](mention://{kind}/{target})"
    final = mention+" "+_FINAL+" "+canonical(dict(review,request=route["request"],review_id=rid,
                                                     action=result["action"],status=result["status"]))
    final_id = _post(rt,route,_FINAL,final,result_id,"lead",evidence)
    return dict(progress,status="returned" if final_id else "pending",comment_id=final_id)
