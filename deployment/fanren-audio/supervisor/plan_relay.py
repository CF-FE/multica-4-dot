"""Only the live assigned Run posts its own two original 120 messages."""
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
if __name__=="__main__":
    sys.path.insert(0,str(HERE))
import plan_first as plan
import first_window as exchange
import first_cast as cast
import role_window as w
from first_episode import require, canonical, digest, uuid, load

CONTROL=HERE.parent/("MulticaWindow-"+plan.APPROVAL)


def validate(req,coords,kind,window=None):
    body=w.payload(req["content"])
    parent=window or w.ROOT
    require(req==exchange._request(coords,kind,parent,body) and
            all(body[k]==coords[k] for k in w.COORDS) and coords["slot_id"]==plan.SLOT,
            "foreign request")
    if kind=="grant":
        start,end=map(w.instant,(body["starts_at"],body["ends_at"]))
        require(w.now()>=start and end-start==w.WINDOW and w.now()<start+w.timedelta(seconds=70)
                and body==dict(resource=w.RESOURCE,status="granted",starts_at=w.iso(start),ends_at=w.iso(end),
                    operation_id=req["operation"],**{k:coords[k] for k in
                    (*w.COORDS,"grant_id","binding_sha256","freeze_sha256")}),"foreign grant")
    else:
        require(kind=="return" and body["window_id"]==uuid(window) and body["result"]=="planned"
                and body["status"]=="returned" and body["generation_calls"]==0
                and body.keys()==set(w.COORDS)|{"resource","status","result","window_id","generation_calls","supervisor_sha256"}
                and len(bytes.fromhex(body["supervisor_sha256"]))==32,"foreign return")
    return body


def run(pin):
    import run_scope, first_station, guard_writer
    spec=plan.inputs()
    ctx=run_scope.identity(Path.cwd(),os.environ)
    task=ctx["id"]
    require(ctx["agent_id"]==spec["writer"] and ctx["issue_id"]==spec["issue_id"]
            and ctx["workspace_id"]==spec["workspace_id"],"wrong worker")
    ctx["temp"]=run_scope.scratch(ctx["cwd"])
    def read(*args):
        return run_scope.native(ctx,*args)
    def live():
        require(first_station.assigned(spec,task,read)=="in_progress","no current assignment")
        runs=read("issue","runs",ctx["issue_id"],"--active")
        run_scope.check_run(ctx,runs)
        require(runs[0]["kind"]=="direct" and not runs[0].get("trigger_comment_id") and
                not runs[0].get("restricted") and guard_writer.native_identity()[0]==task,"need direct Run")
    def wait(kind):
        path=CONTROL/(task+"."+kind)
        until=time.monotonic()+180
        while not path.is_file():
            require(time.monotonic()<until,"no operator acknowledgement")
            time.sleep(1)
        require(path.resolve()==path and path.stat().st_nlink==1 and path.stat().st_size<8192,"invalid control")
        return load(path.read_bytes())
    def post(request):
        live()
        r=read("issue","comment","add",w.SCHEDULE,"--parent",request["parent"],
               "--content",request["content"],"--idempotency-key",request["operation"])
        require(r["content"]==request["content"] and r["source_task_id"]==task and
                r["author_id"]==spec["writer"] and r["parent_id"]==request["parent"] and w.immutable(r),
                "unconfirmed schedule post")
        return uuid(r["id"])
    live()
    require(read("issue","get",w.SCHEDULE)["project_id"]==spec["project_id"],"unavailable schedule")
    require(run_scope.capture(ctx["temp"],[sys.executable,"-IBS",str(HERE/"run_scope.py"),"_probe"])
            ==run_scope.PAYLOAD,"temporary output mismatch")
    session=ctypes.c_uint()
    require(ctypes.windll.kernel32.ProcessIdToSessionId(os.getpid(),ctypes.byref(session)),"no session")
    report=ctx["temp"]/"planner"
    with report.with_suffix(".ready").open("xb") as f:
        f.write(canonical(dict(task=task,session=session.value,pin=pin)))
    coords=cast.dispatch_fields(dict(spec,enabled=True),plan.SLOT,0,task)
    grant=wait("grant")
    body=validate(grant,coords,"grant")
    window=post(grant)
    auth=wait("observe")
    require(auth==dict(task=task,session=session.value,pin=pin,window=window,
                       grant=digest(canonical(grant)),approval=plan.APPROVAL) and
            w.now()+w.JOB_TIME<w.instant(body["ends_at"]),"stale or foreign readback")
    live()
    call=subprocess.run([sys.executable,"-IBS",str(HERE/"plan_first.py"),pin,
                         task,window,digest(canonical(auth))],env=run_scope.isolated_env(ctx["temp"]),
                        stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=105)
    require(call.returncode==0 and len(call.stdout)<4096,"uncertain planning process")
    data=call.stdout
    result=load(data)
    require(result["execution_permitted"] is False and result["reserved"] is False
            and result["window"]==window and result["run"]==task,"invalid observation")
    with report.with_suffix(".result").open("xb") as f:
        f.write(data)
    ret=wait("return")
    validate(ret,coords,"return",window)
    return dict(window=window,returned=post(ret),observation=digest(data),execution_permitted=False)


if __name__=="__main__":
    try:
        plan.trusted(sys.argv[1])
        print(json.dumps(run(sys.argv[1])))
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,"winerror",None),file=sys.stderr)
        sys.exit(2)
