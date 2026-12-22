"""Operator inventory of a disabled candidate. No native grants or runtime inputs are issued."""
from datetime import datetime, timezone
from functools import lru_cache
import os
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import first_cast
import first_guard
import first_intake as intake
import first_release
import first_registry
import role_window
import voice_inputs
import voice_sources
from first_episode import asset, canonical, compile_turns, digest, load, require, uuid
from first_handoff import DECISIONS, decision

SUMMARY = "110e6189f783e8fc0e3ea2f20aae5d5fce92f1325c4735f8eb83c40b171604e6"
HOLD = "7984f72c25ef3b23546d100e604203d29edfce98276310595f1004062b172794"


def coverage(spec, report, speakers, records):
    require(report["execution_permitted"] is False and spec["enabled"] is False
            and report["roles"].keys() == speakers.keys() == records.keys(), "different coverage")
    pilots = set(spec["pilot_turns"])
    result, blocked, seen = {}, [], set()
    for name, slots in speakers.items():
        item = report["roles"][name]
        record = records[name]
        fixed = name in spec["required_base"]
        require(record["execution_permitted"] is False and record["contract"]["speaker"] == name
                and (record["approval_snapshot"]["approved"] is False if fixed else
                     record["approval_snapshot"] is None), "unexpected approval")
        affected, group = [], []
        for (slot,_), detail in zip(slots, item["turns"], strict=True):
            key = "P"+slot["turn"]
            require(key not in seen and detail["slot"] == slot["id"]
                    and detail["text_sha256"] == slot["sha256"], "wrong turn")
            seen.add(key)
            if key in pilots:
                group.append(key)
            if detail["status"] != "ready" or detail["max_calls"] != 1:
                affected.append(key)
        blocked.extend(affected)
        result[name] = dict(turns=len(slots), pilots=group, budget_blocked=affected,
                            input="base_draft" if fixed else "builtin_plan")
    require(len(seen)==spec["count"] and pilots <= seen, "missing turns")
    return dict(roles=result, whole_budget_fit=len(seen)-len(blocked), blocked=sorted(blocked),
                pilot_budget_fit=len(pilots.difference(blocked)), pilots=len(pilots),
                pilot_release="requires_whole_episode", execution_permitted=False)


def material(spec, root):
    folder = root/("first-inputs-"+spec["issue_id"]+"-"+spec["version"])
    dst = root/("first-contracts-"+spec["issue_id"])/intake.REVISION
    for path in (folder,dst):
        voice_inputs.private(path)
    batch = load(asset(folder,dict(file="input-batch.json",sha256=intake.BATCH)))
    asset(folder,spec["reference_index"])
    _, speakers = compile_turns(spec,folder)
    report = load(asset(dst,dict(file="summary.json",sha256=SUMMARY)))
    asset(dst,dict(file="freeze.json",sha256=digest(canonical(report["freeze"]))))
    sums, records = {}, {}
    for name, row in report["roles"].items():
        sums[name] = row["candidate_sha256"]
        records[name] = load(asset(dst,dict(file=row["character_id"]+".json",sha256=sums[name])))
    manifest = asset(dst,dict(file="manifest.json",sha256=intake.RECEIPT_SHA256))
    require(manifest == intake.manifest(batch,sums) and report["batch_sha256"] == intake.BATCH
            and report["freeze"]["execution_id"] == spec["freeze_execution"], "different candidate")
    return coverage(spec,report,speakers,records)


def freeze(spec, read):
    freeze_spec = dict(spec,freeze_attachment=spec["text_attachment"], evidence=dict(freeze=intake.FREEZE),
                       freeze_approval="01a298a3-4795-73dd-9455-ea88eabb5c2b",
                       freeze_review="01a298b8-9292-75e9-a81f-fa7aa5fa4f69")
    first_guard.confirm(freeze_spec,first_cast.attest_freeze(freeze_spec,read))
    return "existing_receipt_matched"


def source_index(spec, read):
    doc = voice_inputs.inspect(spec,read,issuing=True)  # metadata only, no attachment re-download
    pin, ids = voice_inputs.confirmed(spec,doc,read)
    require(pin["sha256"] == intake.APPROVAL and len(ids) == spec["roles"], "different issuer")
    return dict(metadata_sources=len(doc["sources"]), issued_ids=len(ids))


def writer(spec,read):
    agent = read("agent","get",spec["writer"])
    voice_sources.available(agent)
    require(agent["id"]==spec["writer"] and agent["workspace_id"]==spec["workspace_id"]
            and agent["runtime_id"]==spec["writer_runtime"], "unmatched runtime")
    return dict(private_single=agent["permission_mode"]=="private" and not agent["invocation_targets"]
                and agent["max_concurrent_tasks"]==1, state=agent["status"],
                instruction="probe_only_stopped" if digest(agent["instructions"].encode())==HOLD else "review_required")


def assignment(spec,read):
    card = first_cast.current_project(spec,read)
    return dict(status=card["status"],assigned=card["assignee_type"]=="agent"
                and card["assignee_id"]==spec["writer"],blocked=card["blocked_count"],
                active_runs=len(read("issue","runs",spec["issue_id"],"--active")))


def checked_schedule(spec,read,*,peer=None):
    """Inspect the original scheduler under its lock. Never relay or settle an intent."""
    import first_bridge
    import first_window
    binding=dict(owner_id=spec["writer"], workspace_id=spec["workspace_id"],project_id=spec["project_id"])
    require(spec["issue_id"]==role_window.FIRST_ISSUE, "wrong schedule target")
    with role_window.claim_lock():
        index=first_guard.schedule_index(binding)
        supervisor=first_bridge.sources().get("supervisor")
        def progress(_):
            return index
        rows,owners=role_window.snapshot(read,binding,supervisor=supervisor,progress=progress)
        for row in rows:
            voice_sources.available(row)
        held=[(owner,g[k]) for owner,(g,e) in owners.items() for k in g.keys()-e.keys()]
        target=sum(grant["issue_id"]==spec["issue_id"] for _,grant in held)
        result=dict(unreturned=len(held),target_unreturned=target,owners=len(owners),
                    visible=len(rows),progress=index["progress"],total=index["total"],
                    visible_sha256=index["visible_sha256"],coverage="operator_readback",
                    execution_permitted=False,window_verified=False,
                    handoff="missing_intent" if target else "none_seen")
        pending=role_window.LOCK.with_suffix(".handoff")
        if os.path.lexists(pending):
            first_window._check_folder(pending)
            coords=first_window._coords(first_window._load(pending/"grant.json")["coords"])
            require(all(coords[k]==v for k,v in binding.items()), "foreign pending intent")
            record=first_window._match(rows,owners,coords,pending,False,None)
            result.update(handoff="matched_pending",original=record)
        if peer is not None:
            # One operator lock. The peer reads its own native projection,
            # never calls current() or reserves a window inside this section.
            peer(spec, index, result)
            require(first_guard.schedule_index(binding)==index,"schedule changed during readback")
            result["coverage"]="both_maintenance_hosts"
        return result


def projection(spec,root,read):
    """Mac maintenance copy only. No old contracts, prompts, media, or grant acquisition."""
    import first_direction
    import first_supply as supply
    import voice_catalog
    folder = root/("first-supply-review-"+supply.REVIEW_SHA[:16])
    inputs = root/("first-inputs-"+spec["issue_id"]+"-"+spec["version"])
    for path in (folder,inputs):
        voice_inputs.private(path)
    review=load(asset(folder,dict(file="review.json",sha256=supply.REVIEW_SHA)))
    candidate=supply.input_spec(review)
    require(candidate["issue_id"]==spec["issue_id"] and candidate["enabled"] is False,"wrong scope")
    rows,speakers=compile_turns(candidate,inputs)
    doc=voice_inputs.inspect(candidate, read, issuing=True)
    voice_catalog.check_turns(doc,speakers)
    decision,ids=voice_inputs.confirmed(candidate,doc,read)
    require(candidate["input_approval"]==decision,"wrong signature")
    refs=first_registry.native_references(candidate,doc,ids)
    candidate["library"]=dict(provider="voice-register/v1",references_sha256=digest(canonical(refs)))
    binding=first_registry.native_binding(candidate,folder)
    designation=first_registry.status(candidate,read)
    first_direction.check_cast(candidate,speakers)
    division=first_direction.check_contracts(candidate,folder,rows,speakers)
    require(division["projection"]==supply.DIVISION,"wrong segment revision")
    pins=supply.dispatch_pins(candidate,folder,rows,speakers,division)
    return dict(designation=designation["comment"],references_sha256=binding,slots=len(pins),
                roster_sha256=digest(canonical(pins)),execution_permitted=False)


def next_actions(result):
    """Advice only. State concerning one action may never authorize a different one."""
    actions=[]
    events=result.get("events",{}).get("pending")
    if events and any(e.get("explicit_stop") for e in events):
        actions.append("stop_affected_action_and_reconcile")
    elif events:
        actions.append("hold_for_origin_review")
    elif events is None or result.get("freeze")!="existing_receipt_matched":
        actions.append("reconcile_original_freeze")
    else:
        actions.append("reuse_existing_freeze_receipt")
    if result.get("library",{}).get("status")!="source_designated":
        actions.append("check_designation_or_conflict")
    else:
        actions.append("verify_source_and_runtime_independently")
    guard=result.get("guard",{})
    if guard.get("issue_tickets")!=0 or guard.get("issue_used")!=0 or guard.get("faults")!=0:
        actions.append("reconcile_recording_history")
    if result.get("schedule",{}).get("unreturned")!=0:
        actions.append("reconcile_window")
    if not result.get("before_cutoff"):
        actions.insert(0,"stop_new_work")
    return actions


def inspect(spec, root, reader):
    require(spec["enabled"] is False,"expected disabled baseline")
    spec = dict(spec,**spec["roles_binding"])
    read = lru_cache(maxsize=None)(reader)  # only this observation; never used for consumption
    result = dict(issue=spec["issue_id"], revision=intake.REVISION, summary=SUMMARY,
                  observed=datetime.now(timezone.utc).isoformat(), expiry=spec["valid_until"],
                  before_cutoff=datetime.now(timezone.utc)<datetime.fromisoformat(spec["valid_until"]),
                  execution_permitted=False, live_balance="unknown", routes="requires_assigned_run",
                  formal_inputs="not_verified", writer_access="not_verified", release="disabled")
    checks = {name:(lambda ref=ref:decision(spec,read,ref)) for name,ref in DECISIONS.items()}
    import first_handoff
    checks.update(candidate=lambda:material(spec,root), projection=lambda:projection(spec,root,read),
                  formal_inputs=lambda:first_handoff.readback(first_handoff.prepare(root,read),read),
                  freeze=lambda:freeze(spec,read),
                  events=lambda:first_guard.freeze_events(spec), library=lambda:first_registry.status(spec,read),
                  registration=lambda:source_index(spec,read), writer=lambda:writer(spec,read),
                  assignment=lambda:assignment(spec,read), schedule=lambda:checked_schedule(spec,reader),
                  guard=lambda:first_guard.recording_inventory(spec))
    for name, fn in checks.items():
        try:
            result[name] = fn()
            require(result[name] is not None, "missing observation")
        except (KeyError,ValueError,TypeError,IndexError,OSError,subprocess.SubprocessError) as exc:
            result[name] = dict(status="unconfirmed", error=type(exc).__name__)
    result["next_actions"]=next_actions(result)
    return result


if __name__=="__main__":
    require(sys.platform=="darwin" and sys.flags.isolated and sys.flags.dont_write_bytecode and
            (len(sys.argv)==1 or sys.argv[1:]==["schedule"] or (len(sys.argv)==3 and sys.argv[1]=="history")) and not any(os.getenv(k) for k in ("MULTICA_AGENT_ID","MULTICA_TOKEN",
            "MULTICA_TASK_ID","MULTICA_TASK_ENV_FILE")), "maintenance only")
    spec = first_release.baseline()
    def read(*args):
        return load(subprocess.check_output(["multica","--workspace-id",spec["workspace_id"],*args,
                                           "--output","json"],timeout=25,stderr=subprocess.DEVNULL))
    require(read("user","profile","get")["id"]==spec["catalog_writer"],"wrong operator")
    if sys.argv[1:]==["schedule"]:
        info=checked_schedule(dict(spec,**spec["roles_binding"]),read)
        print(canonical(info).decode())
        sys.exit()
    if len(sys.argv)==3:
        result=first_guard.recording_history(dict(spec,**spec["roles_binding"]),sys.argv[2])
        print(canonical(result).decode())
        sys.exit()
    print(canonical(inspect(spec,Path.home()/".multica/integrations",read)).decode())
