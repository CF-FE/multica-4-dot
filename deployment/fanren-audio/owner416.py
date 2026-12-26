"""Dedicated Win supervisor. One pre-authorized dispatch per invocation."""
from contextlib import closing
from hashlib import sha256
import os
from pathlib import Path
import sys
import subprocess
import threading
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
import host416 as h
import state416 as st
import trusted_take as win
from state416 import need, read, save
from host416 import HOME, ROOT, OWNER, b


def observe_attempt(spec):
    with closing(st.database(HOME)) as db:
        return db.execute("SELECT operation,binding,wav,receipt FROM attempts WHERE slot=?",
                          (spec.n,)).fetchone()


def check_live(s):
    need(time.time()<s.key["expires"] and not any(p.exists() for p in
         (OWNER/"STOP", ROOT/"STOP", HOME/"inputs"/"REVOKED",ROOT/(s.key["execution"]+".stop"))))

def route(s):
    # No use of the worker token. Native route_actor permits the actual lead.
    task,token = b.guard.native_identity()
    need(task!=s.key["run"])
    row = b.guard.request(token,dict(mode="route_check",task=task,scope=s.origin["id"],
                                     execution=s.key["execution"]))
    a = row["actor"]
    need(a["agent"]==a["lead"]==s.key["supervisor"] and a["task"]==task
         and a["specialist"]==h.S["agent"] and all(a[k]==h.S[k] for k in ("workspace","project","issue"))
         and row["scope"]==s.origin["id"] and row["execution"]==s.key["execution"]
         and all(row[k]==s.origin[k] for k in ("action","candidate","purpose"))
         and row["review"]==s.review["id"] and row["review_sha"]==s.review["sha"])
    return row["status"]


def audit(s):
    result = dict(identity=s.key, retry=False, status="UNKNOWN")
    try:
        result["guard"] = route(s)
        if (s.owner/"terminal").is_file():
            terminal = read(s.owner/"terminal")
            need(terminal["identity"]==s.key and terminal["processes_after"]==0)
            result["terminal"] = terminal
    finally:
        st.once(OWNER/(s.key["execution"]+"."+b.digest(result)+".audit"),result)
    return result


class Watch:
    def __init__(self,s):
        self.spec = s
        self.closed = threading.Event()
        self.good = 0

    def refresh(self):
        s = self.spec
        check_live(s)
        status = route(s)
        allowed = {"eligible"}
        if (s.work/"prepare").exists():
            allowed.add("pending")
        if (s.work/"consume").exists():
            allowed.update(("committed","writer_returned"))
        need(status in allowed)
        self.good = time.monotonic()

    def loop(self):
        try:
            while not self.closed.wait(1):
                self.refresh()
        except BaseException:
            self.good = 0
            st.seal(HOME,self.spec.key)



def evidence(s,out,pin):
    need(sha256(st.plain(out/"request.json").read_bytes()).hexdigest()==pin)
    run = read(out/"run.json")
    need(run["run_id"]==s.key["run"] and run["request_sha256"]==pin
         and run["mutex"]["released"] is True and run["mutex"]["closed"] is True)
    start,end,wave = [read(out/(name+".json")) for name in ("generate-begin","generate-return","wave")]
    need(all(x["api_action"]==run["api_action"] for x in (start,end,wave))
         and start["phrase_slots"]==[s.unit["source_slot"]]
         and all(type(x) is int and x==1 for x in (start["count"],end["count"],end["waveform_count"]))
         and end["sample_rate"]==b.voice.RATE and wave["readback"]=="exact_pcm"
         and read(s.work/"prepare")==read(s.work/"consume")==s.binding)
    pcm = b.voice.wave_info(st, out/(out.name+".wav"))
    need(all(wave[k]==v for k,v in pcm.items()))
    return dict(run=b.json.dumps(run),wav_sha256=pcm["sha256"])


class Owner:
    def __init__(self,cfg,s):
        self.cfg,self.s = cfg,s
        self.job = None
        self.deadline = time.monotonic()+60
        self.next_pulse = 0
        self.parent = None
        self.watch = Watch(s)

    def check(self):
        check_live(self.s)
        need(time.monotonic()<self.deadline and time.monotonic()-self.watch.good<7)
        if self.parent:
            need(win.kernel("WaitForSingleObject",win.D,win.H,win.D)(self.parent,0)==258)
        if time.monotonic()>=self.next_pulse:
            st.pulse(OWNER/"live",self.s.key)
            self.next_pulse = time.monotonic()+1

    def until(self,fn):
        while True:
            self.check()
            value = fn()
            if value:
                return value
            time.sleep(.05)

    def attach(self,stage):
        s = self.s
        cmd = [self.cfg["launcher"],"-I","-B",str(b.HERE/"qa416.py"),"_worker"]
        need(stage["identity"]==s.key and stage["cmd"]==cmd)
        self.job = j = win.PrivateJob(b.voice.PRIVATE_LIMIT)
        self.parent = j.open(stage["parent"])
        parent = win.inspect_process(self.parent)
        handle = j.open(stage["pid"],launcher=True)
        info = win.inspect_process(handle)
        need(info["image"]==cmd[0] and info["created"]==stage["created"]
             and info["parent"]==parent["pid"] and info["session"]==parent["session"]
             and parent["image"]==self.cfg["bridge_python"] and parent["created"]<=info["created"])
        # Check the actual suspended process command while its handle is held.
        query_cmd = ("$ErrorActionPreference='Stop';"
                     f"$p=Get-CimInstance Win32_Process -Filter 'ProcessId={info['pid']}';"
                     "[Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($p.CommandLine))")
        import base64
        raw = subprocess.check_output([r"C:\Windows\System32\WindowsPowerShell1.0\powershell.exe",
                                      "-NoProfile","-NonInteractive","-Command",query_cmd],timeout=4)
        need(base64.b64decode(raw.strip(),validate=True).decode()==subprocess.list2cmdline(cmd))
        # Query the exact primary thread while retaining its process handle.
        th = win.checked(win.kernel("OpenThread",win.H,win.D,win.B,win.D)(0x0800,False,stage["thread"]))
        j.handles.append(th)
        need(win.kernel("GetProcessIdOfThread",win.D,win.H)(th)==info["pid"])
        count = win.D()
        query = win.api("ntdll","NtQueryInformationThread",win.c.c_long,win.H,win.D,win.P,win.D,win.P)
        need(query(th,35,win.R(count),win.c.sizeof(count),None)==0 and count.value==1)
        j.assign(handle)
        out = s.work/s.unit["source_slot"]["id"]
        raw = st.plain(out/"request.json").read_bytes()
        req = b.json.loads(raw)
        need(req["run_id"]==s.key["run"] and req["model_revision"]==h.S["model"]
             and req["method"]=="generate_custom_voice" and req["max_generation_calls"]==1
             and req["issue_id"]==st.ISSUE and req["output"]==str(out/(out.name+".wav"))
             and all(req[k]==v for k,v in s.unit.items()) and read(s.work/"launch")==s.binding)
        self.observer = b.observe(s.key,(j.job,handle),info["pid"],
            lambda key:evidence(s,out,sha256(raw).hexdigest()))
        need(query(th,35,win.R(count),win.c.sizeof(count),None)==0 and count.value==1)
        self.check()
        self.deadline = time.monotonic()+b.voice.WALL_SECONDS
        save(s.owner/"permit",stage)
        child = self.until(lambda:(s.work/"child").exists() and read(s.work/"child"))
        need(child["identity"]==s.key)
        self.worker = j.open(child["pid"])
        actual = win.inspect_process(self.worker)
        need(actual["parent"]==info["pid"] and actual["session"]==info["session"]
             and actual["image"]==self.cfg["interpreter"] and actual["created"]>=info["created"]
             and self.observer.kernel.sample(j.job,self.worker)==(child["pid"],None,2,2))
        self.check()
        save(s.owner/"admit",child)
        wait = win.kernel("WaitForSingleObject",win.D,win.H,win.D)
        self.until(lambda:wait(handle,0)==0)
        need(self.observer.kernel.sample(j.job,self.worker)==(child["pid"],0,0,2))
        result = self.observer.terminal()
        need(result["total_processes"]==2)
        result.update(command=cmd,label="qwen",time_limit_seconds=b.voice.WALL_SECONDS,
                      requested_private_limit=b.voice.PRIVATE_LIMIT,limit_readback=j.limits,
                      stop_reason=None,observation_failures=[],suspended_before_job_assignment=True)
        save(s.owner/"exit",result)
        self.until(lambda:(out/"run.json").exists())
        proof = self.observer(s.key,"start")
        proof.pop("run")
        proof.update(calls=1,exit=0,request_sha256=b.digest(s.binding))
        self.check()
        save(s.owner/"terminal",proof)
        self.parent = None
        return proof

    def run(self):
        s = self.s
        s.owner.mkdir()
        self.until(lambda:observe_attempt(s))
        st.reserve(HOME,s.n,s.key)
        self.deadline = time.monotonic()+180
        self.until(lambda:(s.work/"suspended").exists())
        proof = self.attach(read(s.work/"suspended"))
        self.deadline = time.monotonic()+40
        row = self.until(lambda:(r:=observe_attempt(s)) and r[2] and r)
        final = read(s.work/"final")
        need(row[0]==s.key["execution"] and b.json.loads(row[1])==s.binding==final["binding"]
             and row[2]==proof["wav_sha256"]==final["wav_sha256"]
             and final["receipt_ref"]==row[3]==s.origin["id"]+"/"+row[0])
        b.qa.check_terminal(final)
        # Require independent report confirmation, never just writer files.
        need(route(s)=="writer_returned")
        self.check()
        st.once(OWNER/f"{s.n}.ack",dict(execution=row[0],wav_sha256=row[2],final=b.digest(final)))

    def execute(self):
        # Hard stop even if kernel/ACL/IPC calls stall. KILL_ON_JOB_CLOSE holds
        # independently of the writer. A durable intent precludes a new launch.
        def timeout():
            try:
                st.once(OWNER/"STOP",dict(issue=st.ISSUE))
            finally:
                os._exit(75)
        timer = threading.Timer(490,timeout)
        timer.daemon = True
        timer.start()
        try:
            self.watch.refresh()
            self.poll = threading.Thread(target=self.watch.loop)
            self.poll.start()
            self.run()
        except BaseException:
            try:
                if self.job:
                    self.job.close()
                    self.job = None
            finally:
                st.seal(HOME,self.s.key)
                audit(self.s)
            raise
        finally:
            if self.job:
                self.job.close()
            self.watch.closed.set()
            timer.cancel()


def main():
    cfg = h.installation("owner")
    op = b.qa.identifier(sys.argv[1])
    try:
        s = h.load(op,cfg)
        if sys.argv[2:]==["--audit"]:
            need((OWNER/"STOP").exists())
            print(b.json.dumps(audit(s)))
        else:
            need(len(sys.argv)==2)
            import msvcrt
            with st.plain(OWNER/"session.lock").open("r+b") as lock:
                msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
                Owner(cfg,s).execute()
    except BaseException:
        st.once(OWNER/"STOP",dict(issue=st.ISSUE))
        raise


if __name__=="__main__":
    main()
