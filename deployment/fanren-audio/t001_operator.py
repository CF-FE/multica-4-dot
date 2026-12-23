"""One operator-side connection to the authenticated T001 service over existing SSH."""
import base64
from contextlib import contextmanager
from functools import lru_cache
import json
import os
from pathlib import Path
import select
import subprocess
import sys
from time import monotonic

if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
import first_bridge,first_cast,first_connection,first_guard,first_pair,first_provider,first_window
import first_supply,first_direction,role_window as w
import t001_carry as old
from first_episode import canonical,compile_turns,digest,load,require,uuid,T001_RELEASE,T001_SLOT
from supervisor import t001_gate as gate

INITIAL="0e26c5b8a216917ff3563673b44931c3ce0c60823282e3228e5dcf2c8e18d59e"
RECEIPT="4dad7ef9-f664-4865-aba9-f0b91f233c15"
SID="S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911"


def package(spec,folder):
    turns,speakers=compile_turns(spec,folder)
    groups=first_supply.dispatch_groups(spec,folder,turns,speakers)
    parts=first_direction.check_contracts(spec,folder,turns,speakers)
    slot=first_cast.slot_inputs(spec,groups,parts)[T001_SLOT]
    reg=first_cast.registration_id(spec["issue_id"],spec["freeze"]["sha256"],T001_SLOT,0)
    b=dict(slot,grant_id=spec["grant_id"],registration_id=reg)
    require(first_cast.slot_pin(b)==spec["dispatch_pins"][T001_SLOT],"binding changed")
    claim=first_pair.claim_only(b)
    generation=dict(claim,version="c6adfe38d72f70ab3e20083d8a6a62ba5481a141a1ab463576976ba20330a003")
    return dict(binding=b,generation=generation)


class Operator:
    def __init__(self,spec,run,folder):
        require(os.name=="posix" and digest(canonical(spec))==T001_RELEASE,"wrong issuer")
        self.spec=spec
        self.run=uuid(run)
        self.read=first_connection.reader(spec)
        self.data=package(spec,folder)
        self.coords=first_cast.dispatch_fields(spec,T001_SLOT,0,run)
        self.ledger=old.LEDGER
        self.phase="debited"
        self.terminal=None
        self.window=None
        self.dispatch=None
        self.until=monotonic()+1380

    def recv(self,timeout=200):
        left=min(self.until-monotonic(),timeout)
        require(left>0 and select.select([self.channel.stdout],[],[],left)[0],"operator channel timeout")
        line=self.channel.stdout.readline(65536)
        require(line.endswith(b"\n"),"operator transport closed")
        return load(base64.b64decode(line.strip(),validate=True))

    def send(self,op,value):
        body=base64.b64encode(canonical([op,value]))+b"\n"
        require(len(body)<65536 and self.channel.stdin.write(body)==len(body),"short operator write")
        self.channel.stdin.flush()

    def authority(self,kind,coords):
        if coords!=self.coords:
            return False
        if kind!="read":
            lookup=lru_cache(None)(self.read)
            card=first_cast.current_project(self.spec,lookup)
            task,=lookup("issue","runs",self.spec["issue_id"],"--active")
            require(card["status"]=="in_progress" and card["assignee_id"]==self.spec["writer"]
                    and not card["blocked_count"] and task["id"]==self.run and task["kind"]=="direct"
                    and task["status"]=="running","wrong original assignment")
            old.verify_dispatch(self.spec,lookup("issue","comment","list",self.spec["issue_id"],"--full"))
            first_guard.confirm(self.spec,first_cast.attest(self.spec,lookup))
            gate.check_phase(gate.receipts(self.spec),self.run,"launch" if kind=="grant" else "complete",carry=True)
        return True

    def exchange(self,kind,result=None):
        def relay(packet):
            self.send(kind,packet)
            follow,ack,info=self.recv(30)
            require(follow==("granted" if kind=="grant" else "returned") and info is None,
                    "wrong native acknowledgement")
            return uuid(ack)
        return first_window.exchange(self.read,relay,self.coords,runtime=self.spec["writer_runtime"],
                         authorize=self.authority,supervisor=self.verify_terminal,result=result,
                         progress=first_guard.schedule_index,transfer=True)

    def verify_terminal(self,owner,doc):
        require(self.terminal is not None,"missing supervised result")
        return first_bridge.supervisor(lambda _:self.terminal)(owner,doc)

    def observation(self,stage):
        return gate.observe(lru_cache(None)(self.read),self.spec,self.run,self.window,self.dispatch,stage,carry=True)

    def observe_file(self,info):
        require(info["service_pid"]==self.pid and info["service_sid"]==SID
                and info["ledger"]==self.ledger,"different supervised service or ledger")

    def transition(self,mode,info):
        self.observe_file(info)
        require(mode in ("complete","read"),"wrong operation")
        require(info["pending"] is (self.phase in ("preparing","debited")),"unexpected pending intent")
        with self.observation(mode) as view:
            self.send("lock",dict(info,mode=mode,identity=self.identity,receipt_id=RECEIPT,
                                  receipts=view["receipts"]))
            verb,after,actual=self.recv(15)
            require(verb=="unlock" and after==actual["ledger"],"lost ledger confirmation")
            self.observe_file(actual)
            if mode=="complete":
                self.phase="complete"
            require(actual["pending"] is (self.phase in ("preparing","debited")),"unverified transition")
            self.send("unlock",after)

    def finish(self,received,info):
        self.observe_file(info)
        require(self.phase=="complete" and not info["pending"] and received["ledger"]==self.ledger
                and self.ledger==old.LEDGER,"unconfirmed ledger")
        with self.observation("complete") as view:
            ops=[]
            for action in gate.QUESTIONS:
                row,=[x for x in view["receipts"] if x["action"]==action]
                ops.append(dict(action=action,execution=row["execution"],
                          receipt=dict(action=action,execution=row["committed"],task=row["reported"],
                          registration_id=self.identity["registration_id"],used=bool(row["used"]),
                          status="writer_returned")))
            accounting=dict(identity=self.identity,pending=info["pending"],debited=self.ledger!=INITIAL,
                            tickets_pending=any(not r["used"] for r in view["receipts"]),operations=ops)
            self.terminal=first_provider.scheduler_terminal(self.identity,
                    read_terminal=lambda _:received["record"],read_accounting=lambda _:accounting,transfer=old.LINK)
        result=received["result"]
        require(self.verify_terminal(self.spec["writer"],w.return_document(self.coords,result)),"return mismatch")
        receipt=self.exchange("finished",result)
        require(receipt["status"]=="returned" and receipt["window_id"]==self.window,"unsettled window")
        self.send("returned",receipt["return_id"])
        return dict(receipt=receipt,terminal=self.terminal,result=result)

    def attend(self,channel,ready):
        self.channel=channel
        require(select.select([channel.stdout],[],[],25)[0],"no supervisor connection")
        hello=load(channel.stdout.readline(4096))
        self.pid=hello["service_pid"]
        self.observe_file(hello)
        require(hello["ready"]==self.run and hello["pending"] is True,"unavailable service")
        ready(self.pid)
        print("operator attached",self.run,flush=True)
        op,key,info=self.recv()
        require(op=="grant" and key==self.coords,"foreign grant")
        receipt=self.exchange("grant")
        require(receipt["status"]=="observed","unconfirmed live grant")
        self.window=receipt["window_id"]
        self.coords.update(window_id=self.window)
        self.send("granted",self.coords)
        op,key,info=self.recv(40)
        require(op=="dispatch" and key["run_id"]==self.run and key["window_id"]==self.window,
                "wrong dispatch")
        self.dispatch=uuid(key["dispatch_id"])
        self.identity=dict(resource=w.RESOURCE,owner_id=self.spec["writer"],window_id=self.window,
                           **{k:self.coords[k] for k in w.COORDS})
        with self.observation("launch"):
            self.send("dispatch",self.data)
        print("verified window and dispatch",self.window,self.dispatch,flush=True)
        while True:
            op,key,info=self.recv()
            if op=="index" and key==self.run:
                self.send(op,first_guard.schedule_index(self.spec))
            elif op=="current" and key["coordinates"]==self.coords:
                self.send(op,first_window.current(self.read,self.spec,self.coords,key["operation"],
                              supervisor=self.verify_terminal,authorize=self.authority))
            elif op=="phase" and key in ("launch","read"):
                with self.observation(key) as view:
                    self.send(op,view)
            elif op=="lock":
                self.transition(key,info)
            elif op=="finished":
                return self.finish(key,info)
            else:
                raise ValueError("unexpected operator request")

BUILD="1e482b4503e127e274e4f9a6a91894af9ae7cf7d2c5e498dcc794c7223b18498"
CONTROL="7a28293dd071ed176b8280674a074a43197234ef79ff01b3919847363d3afaae"
HOME="C:\\Program Files\\VoiceTake-"+BUILD[:16]


def attend_once(run,folder):
    """Called only for the single assigned native Run after release review."""
    run=uuid(run)
    cfg=load((Path.home()/".config/decision-service/fanren-cover/audio-speed-bridge/audio-speed-bridge.json").read_bytes())
    spec=load((folder/"first-active.json").read_bytes())
    target=Operator(spec,run,folder/"publisher")
    ssh=["/usr/bin/ssh","-T","-oBatchMode=yes","-oStrictHostKeyChecking=yes","-oConnectTimeout=8",
         "-oForwardAgent=no","-oClearAllForwardings=yes","-oServerAliveInterval=8","-oServerAliveCountMax=2",cfg["ssh_host"]]
    def signal(name):
        code=f"""from pathlib import Path
root=Path({HOME!r})
assert (root/'task').read_text()=={run!r}
with (root/{name!r}).open('x',encoding='ascii') as f:f.write({run!r})
"""
        subprocess.run(ssh+[f'"{HOME}\\runtime\\python.exe" -IBS -'],input=code.encode(),check=True,timeout=18)
    with w.claim_lock(wait=False):
        require(target.authority("grant",target.coords),"different actor")
        _,history=w.snapshot(target.read,target.coords,progress=first_guard.schedule_index)
        old.pre_transfer(w.LOCK.with_suffix(".handoff"),history,target.coords)
        prior,=[r for r in target.read("issue","runs",spec["issue_id"]) if r["id"]==old.RUN]
        require(prior["status"]=="completed" and prior["agent_id"]==spec["writer"]
                and prior["runtime_id"]==spec["writer_runtime"],"original task changed")
        require(first_guard.recording_inventory(spec)==dict(claim=1,produce=1,rework=0,issue_tickets=1,
                    issue_used=1,faults=0),"unexpected spend")
        cmd=f'powershell.exe -NonInteractive -NoProfile -File "{HOME}\\take-control.ps1" -Action Run -ScriptPin {CONTROL} -Run {run}'
        started=subprocess.check_output(ssh+[cmd],stdin=subprocess.DEVNULL,timeout=55).decode().split()
        require(started[:2]==["started",run] and len(started)==3 and int(started[2])>0,"uncertain service startup")
    def ready(pid):
        require(pid==int(started[2]),"service PID changed")
        signal("writer-ready")
    channel=None
    try:
        cmd=f'"{HOME}\\runtime\\python.exe" -IBS "{HOME}\\take_tunnel.py" {run}'
        channel=subprocess.Popen(ssh+[cmd],stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
        result=target.attend(channel,ready)
        require(channel.wait(timeout=15)==0,"return acknowledgment uncertain")
        return result
    finally:
        if channel:
            channel.stdin.close()
            channel.stdout.close()
        signal("close")


if __name__=="__main__":
    require(len(sys.argv)==3 and sys.flags.isolated and sys.dont_write_bytecode,"expected one assigned Run and release")
    folder=Path(sys.argv[2]).resolve(strict=True)
    run=uuid(sys.argv[1])
    with (folder/(run+".intent")).open("xb") as out:
        out.write(canonical(dict(run=run,build=BUILD,control=CONTROL)))
        out.flush()
        os.fsync(out.fileno())
    outcome=attend_once(run,folder)
    with (folder/(run+".receipt")).open("xb") as out:
        out.write(canonical(outcome))
        out.flush()
        os.fsync(out.fileno())
    print(canonical(outcome["receipt"]).decode(),flush=True)
