"""Audit a segment from already-authorized evidence. Never launch a Job or clear pending."""
import re
import subprocess

from first_episode import canonical, digest, load, require, uuid
from first_quota import confirm
from role_window import FIRST_ISSUE
from role_cast import ERRORS, EXECUTION, local


def ledger_history(issue, slot, registration, action):
    """A managed issue has no file fallback, even after a lost response."""
    import first_supervision
    key=dict(issue_id=issue,slot_id=slot,registration_id=registration,action=action)
    proof=first_supervision.source().ledger_history(dict(key))
    require(proof["key"]==key and type(proof["debited"]) is bool
            and type(proof["latest"]) is bool, "unmatched ledger history")
    return proof


def _metadata(item, path):
    path = local(path,item.root)
    require(path.is_file() and path.stat().st_nlink == 1, "invalid metadata")
    return load(path.read_bytes())


def reconcile(item, generation, observed, lookup):
    """Caller supplies the original reviewed Job.subject, verified Cast.observed result
    and authorized lookup(action,execution) for the original binding. Never accept
    self-reported replacements. No model inputs or media are reopened here.
    """
    import guard_writer
    b = item.binding
    claim = item.claim_subject()
    action = item.recording_action
    report = dict(status="unknown", registration=b["registration_id"], slot=item.slot,
                  execution_permitted=False, retry_permitted=False, missing=[])
    missing = report["missing"]

    def receipt(op, subject, task):
        execution = guard_writer.operation(op,subject,b["project_id"])
        summary = report[op] = dict(execution=execution, returned=False)
        try:
            r = lookup(op,execution)
            require(r["task"]==task and r["execution"]==execution and r["action"]==op
                    and r["scope"] and r["decision"], "unmatched receipt")
            summary.update(used=bool(r.get("used")), returned=r["status"]=="writer_returned" and bool(r.get("used")))
        except ERRORS + (subprocess.SubprocessError,):
            summary["unconfirmed"] = True
        if not summary["returned"]:
            missing.append(op)

    stage = "pending"
    try:
        issue=b["issue_id"]
        require(getattr(item,"spec",{}).get("issue_id",issue)==issue, "different issue")
        proof=None
        if issue==FIRST_ISSUE:
            proof=ledger_history(issue,item.slot,b["registration_id"],action)
            require(proof["binding_sha256"]==digest(canonical(b)), "different history binding")
            intent=proof["pending"]
        else:
            path=item.pending_path()
            intent=_metadata(item,path) if path.exists() else None
        report["pending"] = intent is not None
        execution = None
        if report["pending"]:
            execution = {k:uuid(intent["execution"][k]) for k in EXECUTION}
            expected = dict(binding=b,execution=execution,subject=claim)
            require(canonical(intent)==canonical(expected),"foreign pending")
            report["run_id"] = execution["run_id"]
            receipt("recording.claim",claim,execution["run_id"])

        # A committed claim may have failed before either local write.
        try:
            if proof is None:
                confirm(item.folder,b,action)
            else:
                require(proof["debited"], "unverified ledger debit")
            report["debited"] = True
        except ERRORS:
            report["debited"] = None
            missing.append("quota")
        stage = "attempt"
        attempt = _metadata(item,item.claim/"attempt.json")
        ticket = attempt["ticket"]
        task = uuid(ticket["run_id"])
        require(attempt["job_id"] == item.action_key() == claim["operation_id"]
                and attempt["worker_grant_id"] == b["grant_id"]
                and all(canonical(ticket[k]) == canonical(v) for k,v in b.items())
                and digest(canonical(attempt["generation_plan"])) == b["segment"]["plan_sha256"],
                "different original attempt")
        if execution is not None:
            require(all(ticket[k]==v for k,v in execution.items()),"foreign pending")
        else:
            report["run_id"] = task
            receipt("recording.claim",claim,task)
        stage = "generation_subject"
        if generation is None:
            generation = attempt["generation_subject"]
        require(all(claim[k]==generation[k] for k in ("resource","operation_id","grant_id",
                "workspace_id","project_id","issue_id")) and re.fullmatch("[a-f0-9]{64}",generation["version"]),
                "different generation")
        receipt(action,generation,task)
        if report["debited"] is not True:
            return report
        stage = "terminal"
        require(observed["registration_id"]==b["registration_id"] and observed["slot_id"]==item.slot
                and observed["job_id"]==attempt["job_id"] and observed["run_id"]==task, "unrelated Job")
        job = observed["job"]
        active = job["own_job_active_processes_after"]
        require(type(active) is int and active>=0 and type(job["pid"]) is int and job["pid"]>0,
                "unknown process")
        if active:
            report["status"]="in_flight"
            missing.append("exit")
            return report
        code = job["actual_exit_code"]
        require(type(code) is int and all(re.fullmatch("[0-9a-f]{64}",observed[k])
                for k in ("request_sha256","terminal_sha256")), "missing original terminal")
        report["terminal_sha256"]=observed["terminal_sha256"]
        stage="output"
        if observed["status"]=="complete" and code==0:
            require(re.fullmatch("[0-9a-f]{64}",observed["wav_sha256"]) and
                    observed["sha256"]==observed["wav_sha256"],"missing verified output")
            report.update(wav_sha256=observed["wav_sha256"],
                          status="output_guard_unconfirmed" if missing else "output_verified")
        elif observed["status"]=="failed" and code!=0 and not observed.get("wav_sha256"):
            # Cast.observed checks mutex release, exit and absence of return/WAV artifacts.
            report["status"]="failed_guard_unconfirmed" if missing else "failed_verified"
        else:
            missing.append(stage)
    except ERRORS:
        missing.append(stage)
    return report


def native(item):
    """Assigned Win operator only. No replacement subjects or writes on a lost ACK."""
    import guard_writer
    import first_identity
    require("segment" in item.binding and item.execution, "expected a windowed segment")

    def lookup(action, execution):
        actor, token, rules = guard_writer.resolve(action)
        first_identity.verify(item.spec,actor,item.execution["run_id"],item.clock())
        rule, = [r for r in rules if r["action"]==action and execution in r["executions"]
                 and r["adapter"]=="external_effect"
                 and all(r[k]==actor[k] for k in ("workspace","project","issue","agent"))]
        value=guard_writer.request(token,dict(mode="receipt",task=actor["task"],
                                            scope=rule["id"],execution=execution))
        require(value["scope"]==rule["id"] and value["decision"]==rule["decision_id"],
                "different receipt")
        return value

    return reconcile(item,None,item.observed(),lookup)


def pending_history(issue, slot, retry, task):
    """Original claim and debit only. No dispatch, EpisodeCast constructor, media, or model."""
    from datetime import datetime,timezone
    from types import SimpleNamespace
    import first_cast as fc
    import first_identity
    import guard_writer
    spec=fc.installed(issue)
    actor,token,rules=guard_writer.resolve("recording.claim")
    first_identity.verify(spec,actor,uuid(task),datetime.now(timezone.utc))
    require(spec["directory"]=="clou"+str(int(spec["issue_number"]))+"-"+spec["episode"].replace("-",""),
            "wrong ledger location")
    require(spec["issue_id"]==issue,"different issue")
    registration=fc.registration_id(issue,spec["freeze"]["sha256"],slot,retry)
    action="recording.rework" if retry else "recording.produce"
    if issue==FIRST_ISSUE:
        proof=ledger_history(issue,slot,registration,action)
        row=proof["pending"]
        require(row and proof["binding_sha256"]==digest(canonical(row["binding"])), "no matching pending")
    else:
        root=fc.work_root(spec,history=True)
        folder=local(root/spec["directory"],root)
        row=_metadata(SimpleNamespace(root=root),folder/"first-claim.pending.json")
    b=row["binding"]
    require(all(b[k]==spec[k] for k in ("workspace_id","project_id","issue_id","episode","grant_id"))
            and b["slot_id"]==slot and b["registration_id"]==registration
            and b["freeze_sha256"]==spec["freeze"]["sha256"] and b["source_sha256"]==spec["tsv"]["sha256"]
            and re.fullmatch(r"T[0-9]{3}_[0-9]{3}_[0-9]{3}",slot), "wrong pending registration")
    if "segment" in b:
        require(b["segment"]["projection"]==spec["segments"]["projection"],"different split")
    coordinates={k:uuid(row["execution"][k]) for k in EXECUTION}
    item=object.__new__(fc.EpisodeCast)
    item.binding,item.slot=b,slot
    subject=item.claim_subject()
    require(canonical(row)==canonical(dict(binding=b,execution=coordinates,subject=subject)),"intent changed")
    op=guard_writer.operation("recording.claim",subject,spec["project_id"])
    result=dict(status="unknown",claim=op,registration=registration,debited=None,
                output_verified=False,retry_permitted=False,execution_permitted=False)
    try:
        if issue==FIRST_ISSUE:
            require(proof["debited"],"unverified ledger debit")
        else:
            confirm(folder,b,action)
        result["debited"]=True
    except ERRORS:
        result["quota_unconfirmed"]=True
    matches=[r for r in rules if r["action"]=="recording.claim" and op in r["executions"]
             and r["adapter"]=="external_effect"
             and all(r[k]==actor[k] for k in ("workspace","project","issue","agent"))]
    if len(matches)!=1:
        return result
    rule,=matches
    receipt=guard_writer.request(token,dict(mode="receipt",task=task,scope=rule["id"],execution=op))
    if (receipt and receipt.get("scope")==rule["id"] and receipt.get("execution")==op
            and receipt.get("task")==coordinates["run_id"] and receipt.get("action")=="recording.claim"
            and receipt.get("decision")==rule["decision_id"] and receipt.get("used")):
        result.update(status="claim_used",writer_returned=receipt["status"]=="writer_returned")
    return result
