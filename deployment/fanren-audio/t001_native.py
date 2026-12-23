"""Single native T001 writer. No detached launcher or command listener."""
import base64
import ctypes as ct
from ctypes import wintypes as wt
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import threading

HERE=Path(__file__).resolve().parent
if __name__=="__main__":
    sys.path.insert(0,str(HERE))
import first_bridge
import first_cast as fc
import first_provider
import first_supervision as sv
import role_window as w
from first_episode import canonical,digest,load,require,uuid,T001_RELEASE,T001_SLOT

ISSUE=w.FIRST_ISSUE
ROOT=Path("C:/Users/admin/.multica/integrations")
LAUNCHER=Path("D:/fanren-work/_preparation/qwen-quant-1p7b-20261030-1/venv/Scripts/python.exe")
INTERPRETER=Path("C:/Users/admin/AppData/Roaming/uv/python/cpython-3.11.15-windows-x86_64-none/python.exe")
SERVICE="Multica179Supervisor"
PIPE=r"\\.\pipe\Multica179.Take."
HANDOFF="4dad7ef9-f664-4865-aba9-f0b91f233c15"


def inputs():
    s=fc.installed(ISSUE)
    require(digest(canonical(s))==T001_RELEASE and Path(sys.executable)==LAUNCHER
            and sys.flags.isolated and sys.dont_write_bytecode and sys.version_info[:3]==(3,11,15),
            "unexpected T001 worker")
    return s


def grant_query(handle,mask):
    # Grant the supervisor access to this specific process only. No
    # inheritance, thread modification, token access or memory operations.
    class Trustee(ct.Structure):
        _fields_=[("multiple",wt.LPVOID),("op",wt.DWORD),("form",wt.DWORD),
                  ("kind",wt.DWORD),("sid",wt.LPVOID)]
    class Access(ct.Structure):
        _fields_=[("mask",wt.DWORD),("mode",wt.DWORD),("inherit",wt.DWORD),("who",Trustee)]
    adv=ct.WinDLL("advapi32",use_last_error=True)
    k=ct.WinDLL("kernel32",use_last_error=True)
    sid,old,desc,new=(wt.LPVOID() for _ in range(4))
    ref=ct.byref
    service="S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911"
    h=wt.HANDLE(handle)
    try:
        require(adv.ConvertStringSidToSidW(ct.c_wchar_p(service),ref(sid)),"unknown service")
        require(not adv.GetSecurityInfo(h,6,4,None,None,ref(old),None,ref(desc)) and old.value,
                "no process ACL")
        entry=Access(mask,1,0,Trustee(None,0,0,0,sid))
        require(not adv.SetEntriesInAclW(1,ref(entry),old,ref(new))
                and not adv.SetSecurityInfo(h,6,4,None,None,new,None),"no supervisor rights")
    finally:
        for ptr in (sid,desc,new):
            if ptr.value:
                k.LocalFree(ptr)


def write(pipe,obj):
    data=base64.b64encode(canonical(obj))+b"\n"
    require(len(data)<65536 and pipe.write(data)==len(data),"partial native request")


def read(pipe):
    line=pipe.readline(65536)
    require(line.endswith(b"\n"),"control disconnected")
    return load(base64.b64decode(line[:-1],validate=True))


def verify_local(handle,challenge,kind,run):
    """Bind the peer of this still-open pipe before any native identity proof."""
    from trusted_take import kernel,checked,B,H,P,D
    require(kind in ("writer","worker") and set(challenge)=={"nonce","run","kind","client","service"}
            and challenge["run"]==uuid(run) and challenge["kind"]==kind and challenge["client"]==os.getpid()
            and len(challenge["nonce"])==64 and bytes.fromhex(challenge["nonce"]).hex()==challenge["nonce"],
            "unexpected peer challenge")
    pid=D()
    checked(kernel("GetNamedPipeServerProcessId",B,H,P)(handle,ct.byref(pid)))
    require(pid.value==challenge["service"]>0 and (HERE/"task").read_text()==run
            and (HERE/"started").read_text()==str(pid.value)
            and not any((HERE/n).exists() for n in ("close","restored")),"wrong service instance")
    from first_workspace import _stat
    path=HERE/("verified-"+kind+".json")
    _stat(path)
    proof=load(path.read_bytes())
    issued=proof.pop("issued")
    require(proof==challenge and type(issued) is int and 0<=time.monotonic_ns()-issued<5_000_000_000,
            "unconfirmed or stale service challenge")


def connect(kind,run):
    import guard_writer,msvcrt
    k=ct.WinDLL("kernel32",use_last_error=True)
    create=k.CreateFileW
    create.restype=wt.HANDLE
    create.argtypes=(wt.LPCWSTR,wt.DWORD,wt.DWORD,wt.LPVOID,wt.DWORD,wt.DWORD,wt.HANDLE)
    h=create(PIPE+kind,0x100003,0,None,3,0x100000,None)
    require(h!=wt.HANDLE(-1).value,"no live supervisor")
    pipe=os.fdopen(msvcrt.open_osfhandle(h,os.O_RDWR|os.O_BINARY),"r+b",buffering=0)
    challenge=read(pipe)
    verify_local(h,challenge,kind,run)
    task,token=guard_writer.native_identity()
    require(task==run,"different task")
    proof=guard_writer.request(token,dict(mode="supervisor_identity",role="writer",
                                         task=task,nonce=challenge["nonce"]))
    write(pipe,dict(message=proof["message"],signature=proof["signature"]))
    require(read(pipe)==dict(run=run,pid=os.getpid()),"different pipe client")
    return pipe


class Writer:
    retained=True
    def __init__(self,s,run):
        self.spec=s
        self.run=uuid(run)
        self.pipe=connect("writer",run)
        self.supervision=first_provider.Client(self.send)
        self.child=None
        self.released=False

    def send(self,op,key):
        write(self.pipe,[op,key])
        while True:
            item=read(self.pipe)
            if "reply" in item:
                return item["reply"]
            if item.get("event")=="resume" and op=="launch":
                from trusted_take import kernel,D,H
                require(not self.released and item["identity"]==key and self.child and
                        item["pid"]==self.child[2] and item["thread"]==self.child[3],
                        "wrong or repeated release")
                self.released=True
                require(kernel('ResumeThread',D,H)(self.child[1])==1,"not suspended")
                write(self.pipe,["started",self.child[2]])
            elif item.get("event")=="live" and op=="launch" and self.released:
                # All CLI/attachment work stays with the original parent.
                # The service handles nested index/current requests here.
                self.item.check_actor("recording.produce")
                write(self.pipe,["checked",self.item.execution["window_id"]])
            else:
                raise ValueError("invalid launch exchange")

    def index(self,binding):
        return self.send("index",self.run)

    def current(self,key,op):
        return self.send("current",dict(coordinates=key,operation=op))

    def worker_root(self,issue,*,history):
        require(issue==ISSUE and not history,"unexpected workspace")
        return self.send("root",self.run)

    def stage_suspended(self,item,identity,command,env,cwd):
        import _winapi
        require(self.child is None and not self.released and sv.attended(identity)
                and identity==sv.start_identity(item) and command==item.command(item._launch_inputs[0],str(HERE/"first_cast.py"))
                and Path(command[0])==LAUNCHER and cwd==HERE,"not the installed worker")
        self.item=item
        startup=subprocess.STARTUPINFO()
        self.child=_winapi.CreateProcess(str(LAUNCHER),subprocess.list2cmdline(command),
                 None,None,False,0x4|0x08000000,env,str(cwd),startup)
        process,thread,pid,tid=self.child
        grant_query(process,0x101101)
        require(self.send("attach",dict(identity=identity,pid=pid,thread=tid))==pid,"Job not confirmed")

    def await_exit(self,identity,ctx,nvml):
        # Sample the same protected input and output paths as the old writer.
        # Job membership and exit accounting belong to the service.
        finish=threading.Event()
        alerts=[]
        def watch():
            last=time.monotonic()
            while not finish.is_set():
                try:
                    row=ctx.controls.observe(nvml,watch_dirs=(self.item.output,))
                    now=time.monotonic()
                    reasons=ctx.controls.resource_stop_reasons(row)
                    if now-last>0.25:
                        reasons.append("SAMPLING_GAP_ABOVE_250ms")
                    last=now
                except Exception as exc:
                    reasons=["MONITOR_"+type(exc).__name__]
                if reasons:
                    alerts.extend(reasons)
                    with (self.item.output/"stop.txt").open("x",encoding="ascii") as f:
                        f.write(",".join(alerts))
                    return
                finish.wait(.1)
        monitor=threading.Thread(target=watch,daemon=True)
        monitor.start()
        try:
            terminal=self.supervision.launch(identity)
        finally:
            finish.set()
            monitor.join(2)
        require(not alerts and not monitor.is_alive(),"unsettled resource monitor")
        return terminal

    def close(self):
        import _winapi
        try:
            if self.child:
                p,t,_,_=self.child
                try:
                    if not self.released and _winapi.WaitForSingleObject(p,0)==258:
                        _winapi.TerminateProcess(p,61)
                        require(_winapi.WaitForSingleObject(p,5000)==0,"suspended child still active")
                finally:
                    _winapi.CloseHandle(t)
                    _winapi.CloseHandle(p)
        finally:
            self.pipe.close()


class Worker:
    retained=True
    def __init__(self,s,execution):
        self.run=uuid(execution["run_id"])
        grant_query(-1,0x101000)
        self.pipe=connect("worker",self.run)
        self.execution=execution
        self.spec=s
        self.supervision=first_provider.Client(self.send)

    def send(self,op,key):
        write(self.pipe,[op,key])
        return read(self.pipe)["reply"]

    def admit_worker(self,issue,slot,execution):
        require(execution==self.execution and issue==ISSUE and slot==T001_SLOT,"different worker")
        return self.send("admit",execution)

    def worker_root(self,issue,*,history):
        require(issue==ISSUE and not history,"wrong worker root")
        return self.send("root",self.run)

    def worker_window(self,spec,execution):
        require(spec==self.spec and execution==self.execution,"worker dispatch drift")
        return self.send("live",execution)


def child_entry(issue,slot,rest):
    require(issue==ISSUE and slot==T001_SLOT and len(rest)==5 and rest[1]=="0","wrong T001 child")
    s=inputs()
    execution=dict(zip(fc.role_cast.EXECUTION,rest[2:],strict=True))
    channel=Worker(s,execution)
    first_bridge.SCHEDULER=channel
    try:
        fc.worker(issue,slot,rest[0],0,execution)
        require(channel.send("done",execution)==execution["run_id"],"no acknowledgement")
    finally:
        channel.pipe.close()


def main():
    import run_scope,first_station,guard_writer
    s=inputs()
    context=run_scope.identity(Path.cwd(),os.environ)
    run=context["id"]
    require(context["agent_id"]==s["writer"] and context["issue_id"]==ISSUE
            and context["workspace_id"]==s["workspace_id"],"wrong role")
    context["temp"]=run_scope.scratch(context["cwd"])
    def native(*args):
        return run_scope.native(context,*args)
    def live():
        require(first_station.assigned(s,run,native)=="in_progress","not in progress")
        tasks=native("issue","runs",ISSUE,"--active")
        run_scope.check_run(context,tasks)
        require(len(tasks)==1 and tasks[0]["kind"]=="direct" and not tasks[0].get("restricted")
                and not tasks[0].get("trigger_comment_id") and guard_writer.native_identity()[0]==run,
                "not original direct task")
    def post(issue,parent,body,operation):
        live()
        args=["issue","comment","add",issue,"--content",body,"--idempotency-key",operation]
        if parent:
            args.extend(["--parent",parent])
        reply=native(*args)
        require(reply["content"]==body and reply["source_task_id"]==run and reply["author_id"]==s["writer"]
                and reply.get("parent_id")==parent and reply["issue_id"]==issue
                and not reply.get("deleted_at") and reply["revision"]==1
                and (issue==ISSUE or w.immutable(reply)),"unverified original post")
        return uuid(reply["id"])
    live()
    channel=Writer(s,run)
    first_bridge.SCHEDULER=channel
    try:
        coords=fc.dispatch_fields(s,T001_SLOT,0,run)
        def relay(packet,scope,terminal=None):
            return first_bridge.relay(packet,scope,runtime=s["writer_runtime"],read=native,post=post,
                    authorize=lambda kind,key:key==scope and kind==packet["kind"],
                    confirm=lambda owner,doc:owner==s["writer"] and doc==terminal)
        grant=channel.send("grant",coords)
        window=relay(grant,coords)
        coords=dict(coords,window_id=window)
        require(channel.send("granted",window)==coords,"unconfirmed grant")
        note="/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(coords,sort_keys=True)
        dispatch=post(ISSUE,None,note,digest(note.encode()))
        execution=dict(run_id=run,window_id=window,dispatch_id=dispatch)
        require(channel.send("dispatch",execution)==execution,"dispatch not verified")
        item=fc.EpisodeCast(ISSUE,T001_SLOT,0,execution)
        result=item.submit_retained()
        require(result["status"]=="complete","no verified output, reconcile")
        summary={k:result[k] for k in ("slot_id","run_id","registration_id","window_id","status",
                                       "job","terminal_sha256","wav_sha256")}
        packet=channel.send("finished",summary)
        ack=relay(packet,coords,w.return_document(coords,summary))
        require(channel.send("returned",ack)==ack,"return needs reconciliation")
        print(json.dumps(dict(summary,return_id=ack,disposition=result.get("disposition"))))
    finally:
        channel.close()


if __name__=="__main__":
    main()
