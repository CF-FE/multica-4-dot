"""Read-only status of both operations for an already authorized, windowed plan."""
from hashlib import sha256
import re
from types import SimpleNamespace

import first_cast
import first_identity
import managed_voice
from first_episode import canonical, require, uuid


# CLOU-179 initial take, reviewed candidates in 01a29cca-8d0e-706a-8dd4-58cbed998688.
# These constrain live inputs. They are never credentials or evidence of consumption.
T001_CANDIDATES = {
    "recording.claim": ("26fc3545-3233-57d6-b6f6-716004b6a751",
                        "2a204aa9f166d13a6300f86f4732903e671cae9b49ad7b56c591c3359e7f2033"),
    "recording.produce": ("d2e8b55f-2d08-535c-a14b-9b45dd60ca53",
                          "5e718c6c130b18dcdd1edbc6172ddb15ab2a3e9568eb5d255f46ad7a1c8a1bb3"),
}


def _check_candidates(guard, project, claim, generate):
    for op, subject in (("recording.claim",claim), ("recording.produce",generate)):
        execution = guard.operation(op,subject,project)
        require((execution,sha256(canonical([execution])).hexdigest()) == T001_CANDIDATES[op],
                "T001 live subject differs from reviewed candidate: "+op)


def pilot_index(spec,slots,*,guard=None):
    """Stable lookup references for original pilot claims. No generation identity is inferred."""
    require({k:first_cast.slot_pin(v) for k,v in slots.items()}==spec["dispatch_pins"],
            "different signed slots")
    records=[]
    for turn in spec["pilot_turns"]:
        slot,=[key for key in slots if key.split("_")[0]=="T"+turn[1:]]
        registration=first_cast.registration_id(spec["issue_id"],spec["freeze"]["sha256"],slot,0)
        ticket=dict(slots[slot],registration_id=registration,grant_id=uuid(spec["grant_id"]))
        require(ticket["slot_id"]==slot and ticket["freeze_sha256"]==spec["freeze"]["sha256"]
                and all(ticket[k]==spec[k] for k in ("workspace_id","project_id","issue_id")),
                "foreign pilot binding")
        claim=claim_only(ticket)
        row=dict(slot=slot,registration_id=registration,claim_subject_sha256=sha256(canonical(claim)).hexdigest())
        if guard is not None:
            row["claim_execution"]=uuid(guard.operation("recording.claim",claim,spec["project_id"]))
        records.append(row)
    require(len({r["registration_id"] for r in records})==len(records)>0,"repeated pilot")
    return dict(pilots=records,generation="requires_live_plan",execution_permitted=False)


def claim_only(ticket):
    """Exact claim identity from a verified full ticket, never from dispatch hashes."""
    slot = ticket["slot_id"]
    uuid(ticket["grant_id"])
    require(uuid(ticket["registration_id"]) and ticket["maximum_attempts"] == 1,
            "missing original registration")
    view = object.__new__(first_cast.EpisodeCast)
    view.binding, view.slot = ticket, slot
    return view.claim_subject()


def _read(item, guard, action, subject, *, pinned):
    actor, token, rules = guard.resolve(action)
    task = item.execution["run_id"]
    first_identity.verify(item.spec, actor, task, item.clock(), managed_voice.WALL_SECONDS + 5)
    require(all(subject[k+"_id"] == actor[k] for k in ("workspace","project","issue")), "wrong actor")
    execution = guard.operation(action, subject, actor["project"])
    row = dict(execution=execution, single_candidate=sha256(canonical([execution])).hexdigest())
    matches = [r for r in rules if execution in r["executions"]]
    if not matches:
        # An existing question may not yet be bound. This is not a request to repost.
        return dict(row, status="check_original_question")
    if len(matches) != 1:
        return dict(row, status="ambiguous_binding")
    rule, = matches
    require(rule["action"] == action and rule["adapter"] == "external_effect"
            and all(rule[k] == actor[k] for k in ("workspace","project","issue","agent")),
            "foreign binding")
    row.update(scope=rule["id"], candidate=rule["candidate"])
    value = guard.request(token, dict(mode="receipt",task=task,scope=rule["id"],execution=execution))
    require(value["scope"] == rule["id"] and value["execution"] == execution
            and value["action"] == action and value["decision"] == rule["decision_id"],
            "different execution receipt")
    status = value["status"]
    if status != "not_registered" or value.get("used") or value.get("issued"):
        # No new attempt even for an expired ticket. Retain the original execution.
        return dict(row, status="reconcile", used=bool(value.get("used")),
                    writer_returned=status=="writer_returned" and bool(value.get("used")))
    if not rule.get("review_ref"):
        return dict(row, status="check_original_review")
    if not _capacity(guard, token, task, rule, execution, value):
        return dict(row, status="insufficient_unreserved_uses")
    pinned[action] = (actor,token,[rule])
    return dict(row, status="route_unverified")


def _capacity(guard, token, task, rule, execution, value):
    # remaining is net of used tickets only. Count sibling reservations too.
    ids = rule["executions"]
    maximum = rule["max_uses"]
    review = rule["review_ref"]
    require(type(maximum) is int and 0 < maximum <= len(ids) <= 64
            and ids == sorted({uuid(k) for k in ids})
            and sha256(canonical(ids)).hexdigest() == rule["candidate"]
            and review["revision"] == 1 and re.fullmatch("[a-f0-9]{64}",review["sha"])
            and type(value["remaining"]) is int and 0 <= value["remaining"] <= maximum,
            "unconfirmed recording budget or review")
    if value["remaining"] == 0:
        return False
    # When all operations have one use each, no sibling can occupy this use.
    if maximum == len(ids):
        return True
    free = 1
    for other in ids:
        if other == execution:
            continue
        r = guard.request(token,dict(mode="receipt",task=task,scope=rule["id"],execution=other))
        require(r["scope"]==rule["id"] and r["decision"]==rule["decision_id"]
                and r["action"]==rule["action"] and r["execution"]==other
                and r.get("remaining")==value["remaining"],"inconsistent sibling receipt")
        if r["status"]=="not_registered" and not r.get("used") and not r.get("issued"):
            free += 1
        if len(ids)-free < maximum:
            return True
    return False


def inspect(item, guard):
    """Never consume, prepare, bind, post, grant a window or create a Job."""
    item.ensure_ready()
    item.live()
    plan = item.plan()
    action = item.recording_action
    require(action in ("recording.produce","recording.rework") and plan["execution_permitted"] is False,
            "not a recording plan")
    result = observe_subjects(item, guard, plan)
    item.live()  # Recheck stops after the two route reads.
    item.ensure_ready()
    return result


def observe_subjects(item, guard, plan):
    """Observation only. The caller owns window checks. No ticket operations."""
    action = item.recording_action
    require(action in ("recording.produce","recording.rework") and plan["execution_permitted"] is False,
            "not a recording plan")
    claim, = plan["recording.claim"]
    generate, = plan[action]
    require(claim==claim_only(item.binding) and all(claim[k]==generate[k] for k in
            ("workspace_id","project_id","issue_id","grant_id","resource","operation_id")),
            "different recording target")
    pinned = {}
    records = {op:_read(item,guard,op,subject,pinned=pinned)
               for op,subject in (("recording.claim",claim),(action,generate))}
    routes = "unconfirmed"
    if all(r["status"]=="route_unverified" for r in records.values()):
        try:
            view = SimpleNamespace(resolve=pinned.__getitem__,request=guard.request,operation=guard.operation)
            first_cast.check_pair(view,item.spec,item.execution["run_id"],item.clock(),claim,action,generate)
        except (ValueError, PermissionError):
            routes = "recheck_original_pair"
        else:
            routes = "observed_eligible"
            for row in records.values():
                row["status"] = routes
    return dict(slot=item.slot,registration=item.binding["registration_id"],records=records,
                routes=routes,execution_permitted=False,retry_permitted=False,reserved=False)


def _attempt(item):
    b, spec = item.binding, item.spec
    task = uuid(item.execution["run_id"])
    require(spec["enabled"] is True and b["slot_id"]==item.slot
            and b["grant_id"]==uuid(spec["grant_id"]) and b["freeze_sha256"]==spec["freeze"]["sha256"]
            and b["registration_id"]==first_cast.registration_id(spec["issue_id"],b["freeze_sha256"],
                                                                item.slot,item.retry)
            and item.recording_action==("recording.rework" if item.retry else "recording.produce"),
            "different recording attempt")
    return task,dict(b, **item.execution)


def require_pair(item, guard):
    """Fail closed before native submission. Never accepts a saved observation or issues a ticket."""
    _,expected = _attempt(item)
    item.ensure_ready()
    first_cast.role_cast.check_ticket(item.live(),expected,item.spec["writer"],item.clock(),managed_voice.WALL_SECONDS)
    plan = item.plan()
    require(plan["execution_permitted"] is False, "unexpected recording plan")
    claim, = plan["recording.claim"]
    generate, = plan[item.recording_action]
    require_subjects(item,guard,claim,generate)
    item.ensure_ready()


def require_subjects(item, guard, claim, generate, *, claim_prepared=False):
    """Check the actual Job identities; an already prepared claim stays with its native consumer."""
    task, expected = _attempt(item)
    spec, b, action = item.spec, item.binding, item.recording_action
    require(type(claim_prepared) is bool and claim == claim_only(b) and set(generate)==set(claim)
            and re.fullmatch("[0-9a-f]{64}",generate["version"])
            and all(generate[k]==claim[k] for k in claim if k!="version"),
            "different planned operation")
    first_take = (spec["issue_id"] == first_cast.role_window.FIRST_ISSUE
                  and item.slot == "T001_000_089" and action == "recording.produce")
    if first_take:
        _check_candidates(guard,spec["project_id"],claim,generate)
    first_cast.role_cast.check_ticket(item.live(),expected,spec["writer"],item.clock(),managed_voice.WALL_SECONDS)
    pinned = {}
    for op,subject in (("recording.claim",claim),(action,generate)):
        if claim_prepared and op=="recording.claim":
            continue
        record = _read(item,guard,op,subject,pinned=pinned)
        require(record["status"]=="route_unverified","unverified pair: "+record["status"])
        if first_take:
            rule, = pinned[op][2]
            require(rule["executions"] == [T001_CANDIDATES[op][0]]
                    and rule["candidate"] == T001_CANDIDATES[op][1]
                    and rule["purpose"] == "episode_first_take" and rule["max_uses"] == 1,
                    "wrong T001 scope: "+op)
    # Reuse only these newly resolved rules; check their precise scopes against
    # the service. The real writer still revalidates and consumes.
    view = SimpleNamespace(resolve=pinned.__getitem__,request=guard.request,operation=guard.operation)
    first_cast.check_pair(view,spec,task,item.clock(),claim,action,generate,claim_prepared=claim_prepared)
    first_cast.role_cast.check_ticket(item.live(),expected,spec["writer"],item.clock(),managed_voice.WALL_SECONDS)
