"""Read-only status of both operations for an already authorized, windowed plan."""
from hashlib import sha256

import first_cast
import first_identity
import managed_voice
from first_episode import canonical, require, uuid


def pilot_index(spec,slots):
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
        records.append(dict(slot=slot,registration_id=registration,
                            claim_subject_sha256=sha256(canonical(claim_only(ticket))).hexdigest()))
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


def _read(item, guard, action, subject):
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
    return dict(row, status="route_unverified")


def inspect(item, guard):
    """Never consume, prepare, bind, post, grant a window or create a Job."""
    item.ensure_ready()
    item.live()
    plan = item.plan()
    action = item.recording_action
    require(action in ("recording.produce","recording.rework") and plan["execution_permitted"] is False,
            "not a recording plan")
    claim, = plan["recording.claim"]
    generate, = plan[action]
    require(claim==claim_only(item.binding) and all(claim[k]==generate[k] for k in
            ("workspace_id","project_id","issue_id","grant_id","resource","operation_id")),
            "different recording target")
    records = {op:_read(item,guard,op,subject)
               for op,subject in (("recording.claim",claim),(action,generate))}
    routes = "unconfirmed"
    if all(r["status"]=="route_unverified" for r in records.values()):
        try:
            first_cast.check_pair(guard,item.spec,item.execution["run_id"],item.clock(),claim,action,generate)
        except (ValueError, PermissionError):
            routes = "recheck_original_pair"
        else:
            routes = "observed_eligible"
            for row in records.values():
                row["status"] = routes
    item.ensure_ready()
    return dict(slot=item.slot,registration=item.binding["registration_id"],records=records,
                routes=routes,execution_permitted=False,retry_permitted=False,reserved=False)
