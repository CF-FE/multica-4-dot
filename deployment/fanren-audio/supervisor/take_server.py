"""One T001 service engine, reachable only over the fixed SCM host's stdio."""
from contextlib import contextmanager,closing,ExitStack
from datetime import datetime,timezone
import base64
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
import time

HERE=Path(__file__).resolve().parent
# The SCM host clears the user profile. Resolve unused POSIX defaults
# against the protected package, never against the writer's account.
if os.name=="nt" and __name__=="__main__":
    os.environ["USERPROFILE"]=str(HERE)
sys.path.insert(0,str(HERE))
from first_episode import canonical,digest,load,require,uuid,T001_RELEASE,T001_SLOT
import first_bridge,first_cast,first_pair,first_provider,first_quota,first_supervision as records
import first_workspace as ws
import managed_voice as voice
import role_window as w
from supervisor import ledger_writer,t001_gate
from supervisor.job_observer import AttendedJob
from t001_native import ROOT,HANDOFF,ISSUE,LAUNCHER,INTERPRETER
from trusted_take import PrivateJob,kernel,D,H
import t001_carry as old,t001_paths

DATA=Path("C:/ProgramData/Multica179Supervisor")
LEDGER=ws.ROOT/"clou179-1201"/"first-quota.sqlite3"
INITIAL="0e26c5b8a216917ff3563673b44931c3ce0c60823282e3228e5dcf2c8e18d59e"
SLOT=T001_SLOT
RELEASE=HERE/"first-active.json"


def send(peer,value):
    line=base64.b64encode(canonical(value)).decode("ascii")
    require(len(line)<65535,"message too large")
    print(peer+"!"+line,flush=True)


def receive(peer,accept=False):
    print(peer+("+" if accept else "?"),flush=True)
    line=sys.stdin.buffer.readline(65538)
    require(line.endswith(b"\n") and len(line)<65538,"peer disconnected")
    return load(base64.b64decode(line.strip(),validate=True))


def fixed(path,limit=2**20):
    if path.is_relative_to(t001_paths.ROOT):
        return t001_paths.read(path,limit)
    ws._stat(path)
    require(0<path.stat().st_size<=limit,"wrong evidence size")
    return path.read_bytes()


def operator(op,key):
    send("M",[op,key])
    return receive("M")


def check_deadline(until):
    require(time.monotonic()<until,"expired service step")


class Engine:
    def __init__(self,run):
        self.run=uuid(run)
        self.spec=s=load(fixed(RELEASE))
        require(digest(canonical(s))==T001_RELEASE and s["enabled"],"wrong release")
        self.folder=ROOT/s["directory"]/first_cast.role_cast.LEDGER
        self.new=self.folder/("carry-"+self.run)
        self.output=self.new/"native"/SLOT
        self.claim=self.new/"claims"/SLOT
        self.phase="debited"
        self.original_hash=old.LEDGER
        self.pins=ExitStack()
        self.job=None
        self.sequence="grant"
        self.db=sqlite3.connect((DATA/"supervision.sqlite3").as_uri()+"?mode=rw",uri=True,timeout=2)
        require(self.db.execute("SELECT COUNT(*) FROM supervision").fetchone()==(1,),
                "prior supervisor activity")
        self.actor=dict(workspace=s["workspace_id"],project=s["project_id"],issue=ISSUE,
                        runtime=s["writer_runtime"],agent=s["writer"],task=run,running=True)
        policy=dict(self.actor,reader=s["reviewer"],writer=s["writer"],
                    expires=datetime.fromisoformat(s["valid_until"]))
        self.provider=first_provider.Provider(self.db,policy=policy,principal=self.principal,
                   authorize=self.authorize,launch_fixed=None,observe=None,ledger=ledger_writer)
        first_bridge.SCHEDULER=self

    def principal(self):
        require(self.writer["run"]==self.run and self.sequence=="record","inactive writer")
        return self.actor.copy()

    def authorize(self,actor,op,key):
        require(actor==self.actor and key==self.identity and op not in ("terminal","ledger_history")
                and not (LEDGER.parent/"stop-new").exists() and not (ws.ROOT/"stop-new").exists(),
                "wrong service coordinates or inactive")
        if op=="launch":
            require(self.phase=="debited" and self.job is not None,"not debited")
            first_quota.confirm(LEDGER.parent,self.binding,first_quota.PRODUCE)
        return True

    def observation(self,key,stage):
        require(key==self.identity,"different observation")
        view=operator("phase",stage)
        require(view["coords"]==self.coords and view["dispatch"]==self.execution["dispatch_id"]
                and view["stage"]==stage,"wrong live stage")
        if stage!="read":
            t001_gate.check_phase(view["receipts"],self.run,stage,carry=True)
        return view

    def carried(self):
        """Match the unmodified debit, original actor, earlier failure and artifacts."""
        import t001_carry as old
        require(self.run!=old.RUN and self.db.execute(
            "SELECT branch,dispatched,proof,pin FROM supervision WHERE window_id=? AND identity=?",
            records._key(old.KEY)).fetchall()==[("start",1,None,None)],"old supervisor mismatch")
        fault=load(fixed(DATA/(old.RUN+".fault.json"),403))
        require(fault["error"]=="PermissionError" and fault["code"]==5 and
                fault["stack"][5:8]==[["take_server.py",232,"permit"],["take_server.py",50,"fixed"],
                                       ["first_workspace.py",60,"_stat"]],"wrong launch boundary")
        require(digest(fixed(LEDGER))==old.LEDGER,"debit changed")
        raw=fixed(LEDGER.parent/"first-claim.pending.json")
        require(digest(raw)==old.PENDING,"changed claim intent")
        pending=load(raw)
        b=pending["binding"]
        require(pending==dict(binding=b,execution=old.PREVIOUS,subject=first_pair.claim_only(b))
                and b["registration_id"]==old.REG and b["slot_id"]==old.SLOT,"wrong original binding")
        first_quota.confirm(LEDGER.parent,b,first_quota.PRODUCE)
        with closing(sqlite3.connect(LEDGER.as_uri()+"?mode=ro",uri=True)) as db:
            require(db.execute("SELECT count(*) FROM debits").fetchone()==(1,),"not exactly one debit")
        original=self.folder/"native"/SLOT
        attempt=load(fixed(self.folder/"claims"/SLOT/"attempt.json"))
        req=load(fixed(original/"request.json"))
        ticket=attempt["ticket"]
        require(req["run_id"]==old.RUN and req["authority"]==ticket and
                req["api_action"]==attempt["job_id"]==pending["subject"]["operation_id"] and
                all(ticket[k]==v for k,v in dict(b,**old.PREVIOUS,owner_id=w.FAILED_OWNER).items())
                and set(p.name for p in original.iterdir())=={"cache","request.json"} and
                req["generation_plan"]==attempt["generation_plan"],"prior evidence changed")
        return b,digest(canonical(attempt["generation_plan"]))

    @contextmanager
    def service_ledger_lock(self,identity,mode):
        import t001_carry as old
        require(identity==self.identity and mode in ("read","complete") and self.job is not None
                and (mode=="read" or self.phase=="debited"),"invalid generation-only transaction")
        phase=self.phase if mode=="read" else mode
        view=operator("lock",mode)
        require(view["identity"]==identity and view["mode"]==mode
                and view["ledger"]==old.LEDGER and view["receipt_id"]==HANDOFF
                and view["service_pid"]==os.getppid() and view["service_sid"]==
                "S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911",
                "wrong supervisor or ledger")
        t001_gate.check_phase(view["receipts"],self.run,"complete" if phase=="complete" else "launch",carry=True)
        if phase=="complete":
            record=records.readback(self.db,identity)
            require(not record["pending"] and record["proof"]["job_started"]
                    and record["proof"]["identity"]==identity,"no completed Job")
        else:
            self.job._check_child()
        if self.phase!="complete":
            require(self.carried()==(self.binding,self.plan_pin),"old claim changed")
        yield dict(identity=identity,retry=0,binding=self.binding,receipt_id=HANDOFF,
              generation=self.generation,claim_execution=old.CLAIM,transfer=old.LINK,
              coordinates=self.execution,service_acl=True,exclusive=True,active_window=True,
              claim_used=True,phase=phase,terminal_identity=identity,job_complete=phase=="complete",
              generation_used=phase=="complete",settled=phase=="complete",reconciled_sha256=old.LEDGER)
        require(digest(fixed(LEDGER))==old.LEDGER and operator("unlock",old.LEDGER)==old.LEDGER,
                "debit or accounting acknowledgment changed")
        self.phase=phase

    def attach(self,key):
        require(self.job is None and self.phase=="debited" and key["identity"]==self.identity
                and not self.db.in_transaction,"invalid stage")
        require(self.db.execute("SELECT branch,dispatched,proof FROM supervision WHERE window_id=? AND identity=?",
                records._key(self.identity)).fetchone()==("start",0,None),"no durable start")
        j=self.container=PrivateJob(voice.PRIVATE_LIMIT)
        h=j.open(key["pid"],launcher=True)
        from trusted_take import inspect_process
        initial=inspect_process(h,threads=True)
        self.suspended=initial["threads"]==1 and initial["state"]=="Wait" and initial["reason"]=="Suspended"
        require(self.suspended and initial["thread"]==key["thread"],"launcher not suspended")
        initial={k:initial[k] for k in ("pid","parent","session","created","image")}
        self.samples=0
        require(initial["parent"]==self.writer["pid"] and initial["session"]==self.writer["session"]
                and initial["image"]==str(LAUNCHER.resolve(strict=True))
                and initial["created"]>=self.reserved_at and initial["pid"]==key["pid"],
                "different stage process")
        j.assign(h)
        expected=dict(initial,thread=key["thread"])
        self.job=AttendedJob(self.identity,j.job,h,key["pid"],self.evidence,
                     expected=expected,inspect_process=j.inspect,read_stage=self.observation,
                     send_permit=self.permit,carry=True)
        self.job._check_child()
        self.provider.attended_job=self.provider.observe=self.job
        return key["pid"]

    def root(self):
        return dict(root=str(ROOT),receipt_id=HANDOFF,release=T001_RELEASE,history=False,isolated=True)

    def lookup(self,op,key):
        if op=="root" and key==self.run:
            return self.root()
        if op=="index" and key==self.run:
            return operator(op,key)
        if op=="current" and key==dict(coordinates=self.coords,operation=w.operation("grant",self.coords)):
            return operator(op,key)
        raise ValueError("unknown projection")

    def check_parent(self):
        send("P",dict(event="live"))
        while True:
            op,key=receive("P")
            if op=="checked":
                require(key==self.execution["window_id"],"different window")
                self.observation(self.identity,"read")
                return self.window
            send("P",dict(reply=self.lookup(op,key)))

    def worker(self):
        channel=receive("W",True)
        require(channel["run"]==self.run and channel["session"]==self.writer["session"],"wrong worker")
        op,data=receive("W")
        require(op=="admit" and data==self.execution,"missing worker admission")
        pid=channel["pid"]
        handle=self.container.open(pid)
        reply=self.job.admit_worker(self.identity,self.actor,pid,handle,str(INTERPRETER.resolve(strict=True)))
        self.samples+=1
        send("W",dict(reply=reply))
        while True:
            op,data=receive("W")
            if op=="done" and data==self.execution:
                send("W",dict(reply=self.run))
                break
            if op=="live" and data==self.execution:
                result=self.check_parent()
            elif op=="root" and data==self.run:
                result=self.root()
            elif op=="status" and data==self.identity:
                result=self.provider.request(op,data)
            else:
                raise ValueError("unknown worker operation")
            send("W",dict(reply=result))

    def permit(self,identity,expected):
        require(identity==self.identity and self.phase=="debited","wrong permit")
        require(self.carried()==(self.binding,self.plan_pin),"original debit changed")
        t001_paths.keep(self.pins,self.claim)
        t001_paths.keep(self.pins,self.output)
        attempt=load(fixed(self.claim/"attempt.json"))
        request=fixed(self.output/"request.json")
        req=load(request)
        require(req["authority"]["previous_claim"]==old.LINK
                and digest(canonical(req["generation_plan"]))==self.plan_pin
                and req["authority"]==attempt["ticket"] and req["run_id"]==self.run
                and req["session"]==expected["session"] and req["api_action"]==self.generation["operation_id"]
                and req["source_slot"]["id"]==SLOT and req["output"]==str(self.output/(SLOT+".wav"))
                and all(attempt["ticket"][k]==v for k,v in self.execution.items()),
                "different request before release")
        self.window=attempt["ticket"]["window"]
        self.request_hash=digest(request)
        self.job._check_child()
        start=time.monotonic()
        until=start+voice.WALL_SECONDS
        # Process termination closes our sole Job handle even if a peer
        # disconnects in a nested check or hangs during a model load.
        timer=threading.Timer(voice.WALL_SECONDS,os._exit,args=(75,))
        timer.daemon=True
        timer.start()
        try:
            send("P",dict(event="resume",identity=identity,pid=expected["pid"],thread=expected["thread"]))
            require(receive("P")==["started",expected["pid"]],"not resumed by original writer")
            self.worker()
            require(kernel("WaitForSingleObject",D,H,D)(self.container.launcher,
                    max(0,int((until-time.monotonic())*1000)))==0,"launcher exit unconfirmed")
            check_deadline(until)
            job=self.job.terminal()
        finally:
            timer.cancel()
        command=[str(LAUNCHER),"-I","-B","-X",f"pycache_prefix={voice.RUNTIME/'python-cache'}",
                 str(HERE/"first_cast.py"),"_worker",ISSUE,SLOT,self.spec["grant_id"],"0",
                 *(self.execution[k] for k in first_cast.role_cast.EXECUTION)]
        job.update(label="qwen",command=command,finished_utc=datetime.now(timezone.utc).isoformat(),
                   time_limit_seconds=voice.WALL_SECONDS,requested_private_limit=voice.PRIVATE_LIMIT,
                   limit_readback=self.container.limits,stop_reason=None,observation_failures=[],
                   suspended_before_job_assignment=self.suspended,samples=self.samples)
        return dict(run_id=self.run,api_action=req["api_action"],request_sha256=self.request_hash,job=job)

    def evidence(self,identity):
        require(identity==self.identity,"foreign evidence")
        request=fixed(self.output/"request.json")
        require(digest(request)==self.request_hash,"post-launch request drift")
        data=dict(attempt=load(fixed(self.claim/"attempt.json")),request=request,run=fixed(self.output/"run.json"))
        for name in ("generate-begin","generate-return","wave"):
            data[name]=load(fixed(self.output/(name+".json")))
        wav=self.output/(SLOT+".wav")
        with t001_paths.locked(wav):
            pcm=voice.wave_info(type("Files",(),{"plain":staticmethod(lambda path:require(path==wav,"wrong WAV"))}),wav)
        require(all(data["wave"][k]==v for k,v in pcm.items()),"WAV receipt drift")
        return dict(data,verified_wav_sha256=pcm["sha256"])

    def record(self):
        self.writer=receive("P",True)
        require(self.writer["run"]==self.run,"wrong authenticated Run")
        op,coordinates=receive("P")
        require(op=="grant" and coordinates==first_cast.dispatch_fields(self.spec,SLOT,0,self.run),"foreign grant")
        t001_paths.keep(self.pins,self.folder)
        require(not self.new.exists(),"continuation already exists")
        self.prior_binding,self.plan_pin=self.carried()
        send("P",dict(reply=operator("grant",coordinates)))
        op,window=receive("P")
        require(op=="granted","window receipt missing")
        self.coords=dict(coordinates,window_id=uuid(window))
        require(operator("granted",window)==self.coords,"missing window")
        send("P",dict(reply=self.coords))
        op,self.execution=receive("P")
        require(op=="dispatch" and self.execution==dict(run_id=self.run,window_id=window,
                dispatch_id=uuid(self.execution["dispatch_id"])),"different dispatch")
        self.identity=dict(resource=w.RESOURCE,owner_id=self.spec["writer"],window_id=window,
                           **{k:self.coords[k] for k in w.COORDS})
        package=operator("dispatch",self.execution)
        self.binding=package["binding"]
        require(self.binding==self.prior_binding,"claim and dispatch differ")
        first_cast.dispatch_fields(self.spec,SLOT,0,self.run,window,ticket=self.binding)
        self.generation=package["generation"]
        import guard_writer
        first_pair._check_candidates(guard_writer,self.spec["project_id"],
                                     first_pair.claim_only(self.binding),self.generation)
        self.sequence="record"
        send("P",dict(reply=self.execution))
        while True:
            op,key=receive("P")
            if op=="finished":
                require(self.phase=="complete","ledger not settled")
                final=records.readback(self.db,self.identity)
                proof=final["proof"]
                require(proof["wav_sha256"]==key["wav_sha256"] and proof["terminal_sha256"]==key["terminal_sha256"]
                        and proof["pid"]==key["job"]["pid"],"different returned recording")
                packet=operator("finished",dict(result=key,record=final,ledger=self.original_hash))
                send("P",dict(reply=packet))
                op,ack=receive("P")
                require(op=="returned" and operator("returned",uuid(ack))==ack,"return unresolved")
                send("P",dict(reply=ack))
                return
            if op=="attach":
                value=self.attach(key)
            elif op in ("root","current","index"):
                value=self.lookup(op,key)
            else:
                require(op in ("reserve","ledger_readback","launch","status","complete"),"unknown writer verb")
                value=self.provider.request(op,key)
                if op=="reserve":
                    self.reserved_at=time.time_ns()//100+116444736000000000
            send("P",dict(reply=value))


def main():
    engine=Engine(sys.argv[1])
    try:
        require(receive("M",True)["run"]==engine.run,"wrong operator")
        send("M",dict(ready=engine.run))
        engine.record()
    finally:
        if hasattr(engine,"container"):
            engine.container.close()
        engine.pins.close()
        engine.db.close()


if __name__=="__main__":
    try:
        main()
    except BaseException as exc:
        import traceback
        stack=[(Path(x.filename).name,x.lineno,x.name) for x in traceback.extract_tb(exc.__traceback__)]
        voice.write_new(DATA/(uuid(sys.argv[1])+".fault.json"),dict(error=type(exc).__name__,
                code=getattr(exc,"winerror",None),stack=stack))
        raise
