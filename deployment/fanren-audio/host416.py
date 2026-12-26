"""Managed audio reader and controlled Win launcher, no credential delegation."""
import json
import os
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import time

import qa416 as b
import state416 as st

if b.SELECTION:
    st.bind(b.HERE.parent)
HOME = st.HOME or b.HERE.parent/"unbound"
ROOT = HOME/"work"
OWNER = HOME/"owner"
S = b.S
need = st.need
DEPLOYMENT = None  # pin of operator-managed installation manifest


def installation(role):
    need(os.name == "nt" and DEPLOYMENT and b.HERE == st.BASE/"program")
    st.acl(role)
    st.verify(HOME)
    cfg = st.read(st.BASE/"release.json",DEPLOYMENT)
    need(st.read(st.BASE/"principals.json",b.qa.digest(cfg["pins"]["principals.json"])))
    need(cfg["workspace"]==S["workspace"] and cfg["project"]==S["project"] and cfg["supervisor"] not in (S["agent"],S["reviewer"]))
    b.qa.identifier(cfg["supervisor"])
    for name in ("cert.pem","endpoint.json","guard_writer.py","managed_voice.py","job_observer.py",
                 "qa_contract.py","state416.py","trusted_take.py","owner416.py","route416.py","acl416.ps1"):
        b.checked(b.HERE/name,b.qa.digest(cfg["pins"][name]))
    for name in ("interpreter","launcher","bridge_python"):
        b.checked(Path(cfg[name]),b.qa.digest(cfg["pins"][name]))
    return cfg


def load(op, cfg):
    """Build from protected material, never a request argument or caller's receipt."""
    folder = st.plain(HOME/"inputs"/b.qa.identifier(op))
    ticket = st.read(folder/"ticket.json")
    native = st.read(folder/"origin.json")
    review = st.read(folder/"review.json")
    claim = st.read(folder/"claim.json")
    n = ticket["slot"]
    need(type(n) is int and 0 <= n < len(b.qa.ITEMS))
    item = st.read(HOME/"inputs"/"content.json",b.INPUT)["items"][n]["input"]
    script = st.read(HOME/"inputs"/"script.json",b.qa.SCRIPT)
    plan = st.read(HOME/"inputs"/"plan.json",b.qa.PLAN)
    source, = [t for t in script["turns"] if t["id"]==item["turn"]]
    need(script["episode_id"]==b.qa.PROFILE["episode"] and script["script_version"]==b.qa.PROFILE["version"]
         and script["production_authorized"] is False and plan["execution_permitted"] is False
         and source["text"]==item["text"] and source["character_id"]==item["character_id"]
         and all(item[k]==v for k,v in plan["items"][n].items()))
    row = st.read(folder/"license.json")
    contract = folder/"contract"
    manifest = folder/"manifest.json"
    need(row["issue"]==st.ISSUE and row["preset"]==item["preset_candidate"]
         and row["model"]==S["model"] and row["local_only"] is True
         and row["fee"]==0 and row["permitted"] is True)
    b.checked(contract,b.qa.digest(row["sha256"]))
    m = st.read(manifest,b.qa.digest(ticket["manifest_sha256"]))
    need(m["scope"]==b.qa.PROFILE["usage"] and m["script_sha256"]==b.qa.SCRIPT and m["episode_id"]==b.qa.PROFILE["episode"]
         and m["script_version"]==b.qa.PROFILE["version"])
    slot, = [r for r in m["slots"] if r["turn_id"]==item["turn"]]
    need(slot["contract_sha256"]==row["sha256"] and slot["voice_version"]==item["preset_candidate"]
         and slot["character_id"]==item["character_id"] and slot["text_sha256"]==item["text_sha256"])
    prior = None
    j = b.qa.ITEMS[n]["prior"]
    if j is not None:
        prior = st.read(OWNER/f"{j}.ack")["wav_sha256"]
        need(slot["sha256"]==prior and slot["stage"]=="adopted")
        b.checked(ROOT/str(j)/item["turn"]/(item["turn"]+".wav"),prior)
    else:
        need(not slot.get("artifact") and not slot.get("sha256"))
    turn = dict(turn_id=item["turn"],character_id=item["character_id"],text_sha256=item["text_sha256"],
                voice_version=item["preset_candidate"],contract_sha256=row["sha256"],
                prior_sha256=prior,variant=item["variant"])
    req = dict(schema="fanren.audio-request/v1",action=item["command"],operation=op,
               turns=[turn],script_sha256=b.qa.SCRIPT,acceptance_sha256=b.qa.PLAN,
               manifest_sha256=ticket["manifest_sha256"])
    binding = dict(scope=S,request=req,action=item["action"],direction=item["direction"])
    _, unit = b.material(binding)
    need(b.digest(unit)==ticket["params_sha256"] and ticket["issue"]==st.ISSUE
         and ticket["agent"]==S["agent"] and ticket["supervisor"]==cfg["supervisor"])
    need(native["action"]==item["action"] and native["purpose"]==S["purpose"]
         and native["reviewer"]==S["reviewer"] and native["independent"] is True
         and native["auto_bound"] is True and native["adapter"]=="external_effect"
         and native["id"]==native["decision_id"]=="native_"+b.qa.identifier(native["authorization_source"]).replace("-","")
         and native["candidate"]==b.digest([op]) and native["executions"]==[op]
         and native["max_uses"]==1 and all(native[k]==S[k] for k in ("issue","workspace","project","agent")))
    subject, = native["subjects"]
    need(subject["resource"]==item["turn"] and subject["grant_id"]==ticket["grant"]
         and claim["resource"]==item["turn"] and claim["grant_id"]==ticket["grant"]
         and all(claim[k+"_id"]==subject[k+"_id"]==S[k] for k in ("workspace","project","issue")))
    need(review["reviewer"]==S["reviewer"] and review["issue"]==st.ISSUE and review["decision"]=="passed"
         and review["subject_sha256"]==b.digest(subject) and review["revision"]==1)
    end = datetime.fromisoformat(native["valid_until"])
    need(end.tzinfo is not None and type(ticket["expires"]) is int and type(row["expires"]) is int)
    expires = min(int(end.timestamp()),ticket["expires"],
                  row["expires"],int(b.qa.DEADLINE))
    key = dict(execution=op,run=b.qa.identifier(ticket["run"]),job=b.qa.identifier(ticket["job"]),
               supervisor=cfg["supervisor"],expires=expires,subject_sha256=b.digest(subject))
    expected = dict(binding, **{k:v for k,v in key.items() if k!="execution"})
    spec = Assignment(n,key,expected,native,review,claim,contract,manifest,unit)
    spec.lead_run = b.qa.identifier(ticket["lead_run"])
    need(spec.lead_run != key["run"])
    return spec


class Assignment:
    def __init__(self,n,key,binding,origin,review,claim,contract,manifest,unit):
        self.n,self.key,self.binding,self.origin,self.review = n,key,binding,origin,review
        self.claim,self.contract,self.manifest,self.unit = claim,contract,manifest,unit
        self.work,self.owner = ROOT/str(n),OWNER/str(n)


def confirm_claim(spec):
    # Read only. Job.parent independently repeats the same-Run check on dispatch.
    action = "recording.claim"
    actor,token,rules = b.guard.resolve(action)
    need(actor["task"]==spec.key["run"] and all(actor[k]==S[k] for k in ("workspace","project","issue","agent")))
    op = b.guard.operation(action,spec.claim,S["project"])
    rule, = [r for r in rules if op in r["executions"] and r["action"]==action
             and r["adapter"]=="external_effect" and r["id"].startswith("native_")
             and all(r[k]==S[k] for k in ("workspace","project","issue","agent"))]
    receipt = b.guard.request(token,dict(mode="receipt",scope=rule["id"],execution=op,task=actor["task"]))
    need(receipt["task"]==actor["task"] and receipt["scope"]==rule["id"]
         and receipt["decision"]==rule["decision_id"] and receipt["action"]==action
         and receipt["execution"]==op and receipt["status"]=="writer_returned" and receipt["used"] is True)


def lookup(spec, evidence=False):
    rule = spec.origin
    try:
        actor,token,rules = b.guard.resolve(rule["action"])
    except (TypeError,ValueError,KeyError) as exc:
        raise PermissionError("native identity unavailable") from exc
    key = spec.key
    need(actor["task"]==key["run"] and all(actor[k]==S[k] for k in ("workspace","project","agent","issue")))
    current, = [r for r in rules if r["id"]==rule["id"]]
    for k in ("id","action","level","executions","adapter","candidate","policy","decision_id",
              "agent","workspace","project","issue","purpose","max_uses"):
        need(current[k]==rule[k])
    need(current["review_ref"]=={k:spec.review[k] for k in ("id","sha","revision")})
    need(b.guard.operation(rule["action"],rule["subjects"][0],S["project"])==key["execution"])
    route = b.guard.request(token,dict(mode="route_check",task=key["run"],scope=rule["id"],execution=key["execution"]))
    need(route["execution"]==key["execution"] and route["scope"]==rule["id"]
         and all(route[k]==rule[k] for k in ("action","candidate","purpose"))
         and all(route["actor"][k]==actor[k] for k in ("workspace","project","issue","agent","task"))
         and route["actor"]["specialist"]==S["agent"] and route["review"]==spec.review["id"]
         and route["review_sha"]==spec.review["sha"])
    if not evidence:
        need(time.time()<key["expires"] and not (HOME/"inputs"/"REVOKED").exists())
        allowed = {"eligible"}
        if (spec.work/"prepare").exists():
            allowed.add("pending")
        if (spec.work/"consume").exists():
            allowed.update(("committed","writer_returned"))
        need(route["status"] in allowed)
    return route["status"]


def wait(path, check, seconds=20):
    until = time.monotonic()+seconds
    while not path.exists():
        check()
        need(time.monotonic()<until)
        time.sleep(.05)
    return st.read(path)


class Host:
    root = ROOT

    def __init__(self,cfg):
        self.cfg = cfg

    def snapshot(self,op,evidence):
        s = self.spec = load(op,self.cfg)
        k = s.key
        if not evidence:
            b.qa.current()
            need(b.SELECTION["operation"]==op and b.SELECTION["slot"]==s.n)
        lookup(s,evidence)
        confirm_claim(s)
        if not evidence:
            self.live(k)
        t = dict(workspace_id=S["workspace"],project_id=S["project"],issue_id=S["issue"],
                 grant_id=s.claim["grant_id"],run_id=k["run"],job_id=k["job"],execution_permitted=True)
        return dict(**k,issue=S["issue"],ticket=t,claim=s.claim,request=s.binding["request"],
                    approved=True,independent_pass=True,supervised=True,licensed=True,reviewer=S["reviewer"],
                    actor=S["agent"],params=s.unit,contract=s.contract,manifest=s.manifest)

    def live(self,key):
        b.qa.current()
        need(key==self.spec.key and time.time()<key["expires"] and not (OWNER/"STOP").exists()
             and not (ROOT/"STOP").exists() and not (HOME/"inputs"/"REVOKED").exists())
        st.alive(OWNER/"live",key)
        return True

    def current(self,key):
        self.live(key)
        lookup(self.spec)
        return self.live(key)

    def available(self,key):
        return self.live(key) and lookup(self.spec)=="eligible" and not self.spec.work.exists()

    def acknowledged(self,prior):
        ack = st.read(OWNER/(str(b.qa.parse(prior["binding"]["request"]))+".ack"))
        return ack["final"]==b.digest(prior)

    def arm(self,key,cmd,observer):
        need(cmd==[self.cfg["launcher"],"-I","-B",str(b.HERE/"qa416.py"),"_worker"])
        need(self.current(key) and st.read(self.spec.work/"launch")==self.spec.binding)
        self.cmd = cmd
        return True

    def worker_binding(self):
        key = st.read(OWNER/"live")["identity"]
        s = self.spec = load(key["execution"],self.cfg)
        self.live(key)
        st.save(s.work/"child",dict(pid=os.getpid(),identity=key))
        wait(s.owner/"admit",lambda:self.live(key))
        need(self.admitted(key))
        return s.binding

    def admitted(self,key):
        return self.live(key) and st.read(self.spec.owner/"admit")==dict(identity=key,pid=os.getpid())

    def terminal(self,key):
        need(key==self.spec.key)
        return wait(self.spec.owner/"terminal",lambda:self.live(key))

    def stop_and_reconcile(self,op):
        if op and hasattr(self,"spec"):
            st.once(self.spec.work.parent/(op+".stop"),self.spec.key)
            reconcile(self.spec)

    def supervise(self,cmd,env,cwd,output,dirs,nvml,wall,limit,stop,label):
        import _winapi
        import trusted_take as win
        s = self.spec
        need(cmd==self.cmd and cwd==b.HERE and output==s.work/s.unit["source_slot"]["id"]
             and dirs==[output] and stop==output/"stop.txt" and wall==b.voice.WALL_SECONDS
             and limit==b.voice.PRIVATE_LIMIT and label=="qwen")
        self.current(s.key)
        process,thread,pid,tid = _winapi.CreateProcess(cmd[0],subprocess.list2cmdline(cmd),
            None,None,False,0x08000004,env,str(cwd),subprocess.STARTUPINFO())
        resumed = False
        try:
            stage = dict(identity=s.key,pid=pid,thread=tid,parent=os.getpid(),
                         created=win.inspect_process(process)["created"],cmd=cmd)
            st.save(s.work/"suspended",stage)
            need(wait(s.owner/"permit",lambda:self.live(s.key))==stage)
            self.current(s.key)
            need(win.kernel("ResumeThread",win.D,win.H)(thread)==1)
            resumed = True
            deadline = time.monotonic()+wall
            count = 0
            while True:
                start = time.monotonic()
                self.live(s.key)
                sample = self.controls.observe(nvml,watch_dirs=(output,))
                count += 1
                need(not self.controls.resource_stop_reasons(sample) and not stop.exists()
                     and time.monotonic()<deadline)
                done = _winapi.WaitForSingleObject(process,80)
                need(time.monotonic()-start<.25)
                if done==0:
                    break
                need(done==258)
            terminal = wait(s.owner/"exit",lambda:self.live(s.key))
            return dict(terminal,samples=count)
        finally:
            try:
                if not resumed:
                    _winapi.TerminateProcess(process,1)
            finally:
                _winapi.CloseHandle(thread)
                _winapi.CloseHandle(process)


def reconcile(spec):
    # Original Run and scope only. No prepare, consume, new claim or unlock.
    key = spec.key
    actor,token,rules = b.guard.resolve(spec.origin["action"])
    need(actor["task"]==key["run"] and all(actor[k]==S[k] for k in ("workspace","project","issue","agent")))
    rule, = [r for r in rules if r["executions"]==[key["execution"]] and r["id"]==spec.origin["id"]]
    row = b.guard.request(token,dict(mode="receipt",scope=rule["id"],execution=key["execution"],task=key["run"]))
    need(row["task"]==key["run"] and row["execution"]==key["execution"] and row["scope"]==rule["id"]
         and row["action"]==rule["action"] and row["decision"]==rule["decision_id"])
    record = dict(identity=key,status=row["status"],used=row.get("used"),retry=False)
    st.once(ROOT/(key["execution"]+"."+b.digest(record)+".receipt"),record)
    return record


def connect():
    return Host(installation("writer"))
