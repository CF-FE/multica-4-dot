"""One native Windows role take. The speed bridge retains its own interactive ticket."""
from datetime import datetime, timezone
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import re
import sys
from uuid import UUID

ROOT = Path("D:/fanren-workspace/audio-speed-runtime/role-readers")
CLAIM_FIELDS = {"claim_execution","claim_scope","claim_review","claim_review_sha","claim_candidate","claim_purpose"}
COORDINATOR = "eca63181-1450-4c18-8e4f-038d0012b973"


def require(ok):
    if not ok:
        raise PermissionError("unverified native recording handoff")


def modules(revision):
    require(os.name == "nt" and not os.getenv("SSH_CONNECTION") and
            re.fullmatch("[a-f0-9]{64}",revision))
    path = ROOT / revision
    require(path.resolve(strict=True) == path)
    files = {}
    for f in path.iterdir():
        require(f.resolve(strict=True)==f and f.is_file())
        files[f.name]=sha256(f.read_bytes()).hexdigest()
    require(sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==revision)
    sys.path.insert(0,str(path))
    entry = import_module("win_role")
    for name in ("win_role","role_first","role_cast","managed_voice","role_reader","role_source","role_window"):
        require(Path(import_module(name).__file__)==path/(name+".py"))
    return entry,sys.modules["role_first"],sys.modules["role_cast"]


def live(cast):
    """Re-read the original lead's signed dispatch and its single GPU window."""
    from .receipt import NativeMultica
    import role_first as first
    import role_window
    from .runtime import attach_task
    api = NativeMultica(timeout=8)
    attach_task(api)
    require(Path(api.executable).is_absolute())
    config,profile,site=cast.profiles,cast.profile,cast.binding
    owner,issue,ws=config["owner"],site["issue_id"],site["workspace_id"]
    def read(*args):
        return api._json("--workspace-id",ws,*args,expect=list if args[1] in ("comment","runs") else dict)
    project=read("project","get",site["project_id"])
    card=read("issue","get",issue)
    require(project["workspace_id"]==card["workspace_id"]==ws and project["id"]==card["project_id"]==site["project_id"]
            and project["lead_type"]=="agent" and project["lead_id"]==owner and card["id"]==issue
            and not project.get("archived_at") and not card.get("archived_at") and card["status_category"]=="in_progress"
            and all(b["closed"] or (b["via"]=="stage" and b["identifier"] in profile["stage_exceptions"])
                    for b in card["blocked_by"]))
    notes=read("issue","comment","list",issue,"--full")
    rows={n["id"]:n for n in notes}
    require(len(rows)==len(notes))
    def note(key,kind,author):
        n=rows[key]
        require(n["issue_id"]==issue and n["type"]=="comment" and n["revision"]==1 and not n.get("deleted_at")
                and not n.get("content_truncated") and n["author_type"]==kind and n["author_id"]==author)
        return n
    for group,verify in ((profile,first.check_grant),(profile.get("retake"),first.check_retake),
                         (profile.get("segments"),first.check_segments)):
        if group is None:
            continue
        pin=group["grant"]
        grant=note(pin["id"],"member",pin["author_id"])
        require(grant["parent_id"]==pin["parent_id"] and grant.get("source_task_id")==pin["run_id"]
                and sha256(grant["content"].encode()).hexdigest()==pin["sha256"])
        verify(config,issue,grant)
    require(site["grant_id"]==grant["id"] and not any(
        n["id"]!=grant["id"] and role_window.instant(n["created_at"])>=role_window.instant(grant["created_at"])
        and (n["author_id"]==grant["author_id"] or "FANREN-ROLE-REVOKE/1" in n["content"].splitlines()) for n in notes))
    task=cast.execution
    dispatch=note(task["dispatch_id"],"agent",owner)
    source=note(dispatch["parent_id"],"member",COORDINATOR)
    run,=[x for x in read("issue","runs",issue) if x["id"]==task["run_id"]]
    require(run["agent_id"]==owner and run["status"] in ("running","completed") and run["issue_id"]==issue
            and run["workspace_id"]==ws and run["trigger_comment_id"]==source["id"]
            and source["parent_id"]==grant["id"] and "record-role" in source["content"] and grant["id"] in source["content"])
    coords=dict(site,owner_id=owner,run_id=task["run_id"],window_id=task["window_id"])
    require(dispatch["source_task_id"]==task["run_id"] and dispatch["content"]==
            "/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(coords,sort_keys=True))
    return role_window.verify_window(read,coords)


def worker_check(cast,job,ticket,recheck):
    pair=ticket["continuation"]
    require(live(cast)==ticket["window"])
    _,actor,_,grant,_,execution=job.preflight(cast.slot)
    require(actor["task"]==pair["task"] and grant["id"]==pair["scope"] and execution==pair["execution"])
    recheck(job.operation,grant["id"],execution)


class Take:
    def __init__(self,action,inputs,execution,guard):
        require(action in ("recording.produce","recording.rework") and
                set(inputs)==CLAIM_FIELDS|{"issue","slot","release","dispatch","window","owner_run"})
        require(all(isinstance(v,str) for v in inputs.values()) and
                all(str(UUID(inputs[k]))==inputs[k] for k in ("issue","dispatch","window","owner_run","claim_execution")))
        self.entry,first,role=modules(inputs["release"])
        config=json.loads(self.entry.file(self.entry.HERE/"role_scopes.json"))
        fixed=first.binding(config,inputs["issue"],inputs["slot"])
        self.cast=role.Cast(dict(fixed,run_id=inputs["owner_run"],window_id=inputs["window"],dispatch_id=inputs["dispatch"]))
        self.action,self.execution,self.guard=action,execution,guard
        self.claim=guard.for_claim()
        self.inputs=inputs
        require(action==self.cast.recording_action and self.claim.execution==inputs["claim_execution"]
                and guard.operation("recording.claim",self.cast.claim_subject(),fixed["project_id"])==self.claim.execution)

    def ticket(self):
        c=self.cast
        self.entry.verify_slot(c.binding["issue_id"],c.profile,c.profiles,c.binding,c.slot)
        actor,_,rules=self.guard.resolve(self.action)
        self.guard.check(rules[0],self.execution)
        return dict(c.binding,**c.execution,owner_id=c.profiles["owner"],window=live(c),
                    verified_at=datetime.now(timezone.utc).isoformat(),
                    continuation=dict(scope=rules[0]["id"],execution=self.execution,task=actor["task"]))

    def verify_job(self,cast,job):
        require(cast is self.cast and self.guard.operation(self.action,job.subject(cast.slot),
                cast.binding["project_id"])==self.execution)
        require(self.guard.receipt()["status"] in ("not_registered","expired")
                and self.claim.receipt()["status"] in ("not_registered","expired"))

    def reserve(self,cast,effect):
        require(cast is self.cast)
        def spend():
            live(cast)
            effect()
        return self.claim.run_protected("recording.claim",cast.claim_subject(),spend)

    def reconcile(self):
        c=self.cast
        row=c.observed()
        require(row["status"]=="complete" and row["run_id"]==c.execution["run_id"] and
                row["job"]["actual_exit_code"]==row["job"]["own_job_active_processes_after"]==0)
        claim=json.loads((c.claim/"attempt.json").read_bytes())
        ticket=claim["ticket"]
        require(all(ticket[k]==v for k,v in c.execution.items()) and
                ticket["continuation"]["execution"]==self.execution and
                ticket["continuation"]["scope"]==self.guard.plan["scope"])
        parent=self.claim.receipt()
        require(parent["status"]=="writer_returned" and parent["task"]==ticket["continuation"]["task"])
        return sha256(json.dumps([self.execution,parent["execution"],row["request_sha256"],
                                  row["terminal_sha256"],row["wav_sha256"]]).encode()).hexdigest()


def execute(action, inputs, execution, guard):
    take=Take(action,inputs,execution,guard)
    take.cast.submit(take.ticket,continuation=take)
    return take.reconcile()


def reconcile(action, inputs, execution, guard):
    return Take(action,inputs,execution,guard).reconcile()
