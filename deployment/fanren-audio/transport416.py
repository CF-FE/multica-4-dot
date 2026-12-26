"""One 416 session over an already authorized local SSH mux. No listener."""
import json
import os
from pathlib import Path
import queue
import re
import stat
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parent))
import route416 as route
from route416 import b, st, need

# Independent per-side release pin. No argv or environment binding override.
BINDING = None


def send(out, value):
    data = b.guard.canonical(value)+b"\n"
    need(len(data)<=8192 and out.write(data)==len(data))
    out.flush()


def frames(fd, inbox, lost):
    buf = b""
    try:
        while True:
            chunk = os.read(fd,8192)
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line,buf = buf.split(b"\n",1)
                need(len(line)<8192)
                inbox.put_nowait(json.loads(line))
            need(len(buf)<8192)
    except (OSError,ValueError,queue.Full):
        pass
    finally:
        lost.set()


class Link:
    def __init__(self, fd, out, root, until):
        self.out,self.root,self.until = out,root,until
        self.lost = threading.Event()
        self.inbox = queue.Queue(1)
        threading.Thread(target=frames,args=(fd,self.inbox,self.lost),daemon=True).start()

    def live(self):
        need(not self.lost.is_set())
        self.authorized()

    def authorized(self):
        need(time.time()<self.until and
             not any(os.path.lexists(self.root/name) for name in ("STOP","REVOKED")))

    def read(self, seconds):
        deadline = time.monotonic()+seconds
        while time.monotonic()<deadline:
            self.live()
            try:
                frame = self.inbox.get(timeout=.05)
                self.live()
                return frame
            except queue.Empty:
                continue
        raise TimeoutError("416 channel silent")


def mac_one(link, s, key):
    request = link.read(65)
    response = route.answer(s,request,link.root,key)
    link.live()
    send(link.out,response)


class Receiver:
    def __init__(self, link, verifier, allowed, pin):
        self.link = link
        self.verify = verifier,allowed,pin
        self.lock = threading.Lock()

    def __call__(self,s):
        with self.lock:
            link = self.link
            link.live()
            started = time.monotonic()
            req = dict(context=route.context(s),issued=int(time.time()),nonce=route.secrets.token_hex(32))
            route.check(s,req,time.time())
            st.save(link.root/(req["nonce"]+".ask"),req)
            send(link.out,req)
            status = route.receive(s,link.root,req,started,link.read(route.TTL),*self.verify)
            link.live()
            return status


def protocol(cfg,session):
    policy = cfg["channels"][b.qa.PROFILE["channel"]]
    need(set(policy)==({"verified","restricted","mode","server_policy","subsystem"}
                       if policy["mode"]=="subsystem" else {"verified","restricted","mode","server_policy"}))
    need(policy["verified"] is True and policy["mode"] in ("subsystem","forced")
         and policy["mode"]==session["mode"] and policy["server_policy"]==session["server_policy"]
         and b.qa.digest(policy["server_policy"]) and policy["restricted"] is True)
    if policy["mode"]=="subsystem":
        need(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}",policy["subsystem"]))
    else:
        need("subsystem" not in policy)
    return policy


def command(mux,policy):
    need(policy["mode"] in ("subsystem","forced") and policy["verified"] is True)
    tail = (["-s","audio.invalid",policy["subsystem"]] if policy["mode"]=="subsystem"
            else ["audio.invalid","fanren-audio-request-v1"])
    # Refuse fallback: no direct socket, user config, agent, key, password or forwarding.
    return ["/usr/bin/ssh","-F","/dev/null","-T","-S",str(mux),
            "-oBatchMode=yes","-oProxyCommand=/usr/bin/false","-oIdentityAgent=none",
            "-oIdentityFile=none","-oPubkeyAuthentication=no","-oForwardAgent=no",
            "-oClearAllForwardings=yes","-oStrictHostKeyChecking=yes",
            *tail]


def mac(cfg,s,root,until):
    need(sys.platform=="darwin")
    key = st.plain(Path(cfg["signing_key"]))
    mux = st.plain(Path(cfg["mux"]))
    need(stat.S_ISSOCK(mux.stat().st_mode) and mux.stat().st_ino==cfg["mux_inode"])
    for path in (key,key.parent,mux.parent,root):
        need(path.stat().st_uid==os.getuid() and not path.stat().st_mode & 0o077)
    for name in ("cert.pem","endpoint.json","guard_writer.py"):
        b.checked(b.HERE/name,b.qa.digest(cfg["pins"][name]))
    need(b.guard.native_identity()[0]==s.lead_run)
    with subprocess.Popen(command(mux,cfg["protocol"]),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,env={},close_fds=True) as peer:
        link = Link(peer.stdout.fileno(),peer.stdin,root,until)
        def monitor():
            while peer.poll() is None:
                try:
                    b.qa.current()
                    link.authorized()
                except Exception:
                    peer.kill()
                    return
                time.sleep(.05)
        threading.Thread(target=monitor,daemon=True).start()
        try:
            while peer.poll() is None:
                mac_one(link,s,key)
        except Exception:
            if not link.lost.is_set() or peer.wait(timeout=2)!=0:
                raise
        finally:
            if peer.poll() is None:
                peer.kill()
        need(peer.wait()==0)
        link.authorized()


def win(cfg,s,root,until):
    import host416 as host
    import owner416 as owner
    import msvcrt
    need(root.parent==host.OWNER)
    host_cfg = host.installation("owner")
    local = host.load(s.key["execution"],host_cfg)
    local.protocol=s.protocol
    need(route.context(local)==route.context(s))
    allowed = st.plain(Path(cfg["allowed"]))
    verifier = st.plain(Path(cfg["verifier"]))
    b.checked(verifier,b.qa.digest(cfg["pins"]["verifier"]))
    pin = b.qa.digest(cfg["pins"]["allowed"])
    b.checked(allowed,pin)
    msvcrt.setmode(sys.stdin.fileno(),os.O_BINARY)
    msvcrt.setmode(sys.stdout.fileno(),os.O_BINARY)
    link = Link(sys.stdin.fileno(),sys.stdout.buffer,root,until)
    route.CHANNEL = Receiver(link,verifier,allowed,pin)
    with st.plain(host.OWNER/"session.lock").open("r+b") as lock:
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        owner.Owner(host_cfg,local).execute()
        link.live()


def run(side, action):
    need(side in ("mac","win") and action in ("start","stop","revoke") and BINDING is not None)
    cfg = st.read(b.HERE/"transport.json",BINDING)
    need(cfg["side"]==side and (sys.platform=="darwin" if side=="mac" else os.name=="nt"))
    session = st.read(b.qa.HOME/"inputs"/"session.json")
    root = st.plain(b.qa.HOME/"owner"/b.qa.identifier(session["id"]))
    need(root.is_dir())
    s = SimpleNamespace(**session["assignment"])
    need(s.key["execution"]==b.SELECTION["operation"])
    until = min(session["expires"],s.key["expires"],b.qa.DEADLINE)
    def close(reason):
        try:
            st.once(root/reason,dict(context=session["context"]))
        finally:
            if side=="win":
                st.seal(st.HOME,s.key)
            else:
                st.once(root.parent/"STOP",dict(issue=b.S["issue"]))
    if action!="start":
        close("STOP" if action=="stop" else "REVOKED")
        return
    try:
        b.qa.current()
        policy = protocol(cfg,session)
        endpoint = cfg["endpoints"][b.qa.PROFILE["channel"]]
        need(endpoint["policy"]==b.digest(policy) and endpoint["side"]==side)
        cfg = dict(endpoint,protocol=policy)
        until = min(until,cfg["expires"])
        s.protocol = b.digest(policy)
        need(route.context(s)==session["context"])
        need(time.time()<until and not any(os.path.lexists(root/n) for n in ("STOP","REVOKED")))
        st.save(root/"started",dict(context=session["context"]))
        (mac if side=="mac" else win)(cfg,s,root,until)
        st.save(root/"closed",dict(context=session["context"]))
    except BaseException:
        close("STOP")
        raise


if __name__=="__main__":
    try:
        run(*sys.argv[1:])
    except BaseException:
        print("416 disabled or UNKNOWN",file=sys.stderr)
        sys.exit(1)
