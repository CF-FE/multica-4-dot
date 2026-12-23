"""120 operator. Join the original service terminal and fresh independent account reads."""
from first_episode import canonical, digest, require, uuid
import role_window as w
import plan_first as plan
import re


def check_exit(report, raw, observed, task, session, window):
    parts=observed.split()
    require(len(parts)==12 and parts[:4]==[task,str(session),window,report["request"]]
            and parts[4].isdigit() and parts[5]==str(report["pid"]) and report["pid"]>0
            and re.fullmatch("[0-9a-f]{64}",parts[6])
            and parts[7:]==[digest(raw),"exited","active=0","total=1","exit=0"],"unverified planner exit")


def close(coords, auth, raw, observed, before, after, inventory, histories):
    import json
    import guard_writer
    report=json.loads(raw)
    task,window,registration=[uuid(coords[k]) for k in ("run_id","window_id","registration_id")]
    session=auth["session"]
    require(auth["task"]==task and auth["window"]==window and auth["approval"]==plan.APPROVAL
            and report["request"]==digest(canonical(auth)) and report["run"]==task
            and report["window"]==window and report["registration"]==registration
            and report["slot"]==coords["slot_id"]==plan.SLOT and coords["issue_id"]==w.FIRST_ISSUE
            and coords["binding_sha256"]==plan.BINDING and report["execution_permitted"] is False
            and report["reserved"] is False and report["retry_permitted"] is False,"wrong plan")
    check_exit(report,raw,observed,task,session,window)
    require(before==after and after["pending"] is False and after["stopped"] is True
            and after["debits"]==0 and after["stop_new"] is True
            and all(type(inventory[k]) is int and inventory[k]==0
                    for k in ("faults","issue_used","issue_tickets")), "account change")
    ops=("recording.claim","recording.produce")
    require(set(report["records"])==set(ops) and report["subjects"]["execution_permitted"] is False,
            "incomplete pair")
    for op in ops:
        subject,=report["subjects"][op]
        record=report["records"][op]
        require(all(subject[k]==coords[k] for k in ("issue_id","project_id","workspace_id","grant_id"))
                and subject["resource"]==plan.SLOT and subject["operation_id"]==registration+"/"+plan.SLOT+"/generate_voice_clone/1"
                and guard_writer.operation(op,subject,coords["project_id"])==record["execution"]
                and record["status"] in ("observed_eligible","check_original_question","check_original_review",
                                        "insufficient_unreserved_uses","route_unverified")
                and all(row["execution"]==record["execution"] and row["action"]==op
                        and not any(row[k] for k in ("task","issued","used","committed","reported"))
                        for row in histories[record["execution"]]),"route needs reconciliation")
    proof=dict(service=observed,approval=auth,ledger=after,inventory=inventory,histories=histories)
    result=dict(status="planned",slot_id=plan.SLOT,registration_id=registration,run_id=task,
                window_id=window,supervisor_sha256=digest(canonical(proof)))
    expected=w.return_document(coords,result)
    def supervisor(owner,doc):
        return owner==coords["owner_id"] and canonical(doc)==canonical(expected)
    return result,supervisor,proof
