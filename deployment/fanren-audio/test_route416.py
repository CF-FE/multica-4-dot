"""Offline fixture: real OpenSSH signatures; no real identities, endpoints or keys."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import install_host416 as install
CLIENT, INPUT = (Path(x).resolve() for x in sys.argv[1:])
SSH = Path("/usr/bin/ssh-keygen")


def uid():
    return str(uuid4())


class Split(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        root = Path(cls.tmp.name).resolve()
        install.stage(root/"program",CLIENT,install.aggregate(install.package()))
        from fixture_audio import fixture
        fixture(root,INPUT)
        sys.path.insert(0,str(root/"program"))
        global r,b
        import route416 as r
        b = r.b
        cls.key = root/"fixture"
        subprocess.run([SSH,"-q","-t","ed25519","-N","","-f",cls.key],check=True)
        cls.allowed = root/"allowed"
        cls.allowed.write_text(r.LEAD+" "+cls.key.with_suffix(".pub").read_text())
        cls.pin = sha256(cls.allowed.read_bytes()).hexdigest()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.seen = self.dir/"mac"
        self.seen.mkdir()
        issue = r.st.ISSUE
        op = uid()
        self.s = SimpleNamespace(lead_run=uid(),key=dict(execution=op,run=uid(),job=uid(),
              supervisor=uid(),expires=int(time.time()+60),subject_sha256="a"*64),
              origin=dict(id="fixture",issue=issue,agent=b.S["agent"],executions=[op],
              action="recording.produce",purpose="QA-AUDIO-01",candidate="c"*64),
              review=dict(id=uid(),reviewer=b.S["reviewer"],revision=1,decision="passed",
                          sha="b"*64,subject_sha256="a"*64),binding={},claim={})
        self.actor = dict(agent=r.LEAD,lead=r.LEAD,task=self.s.lead_run,specialist=b.S["agent"],
                          **{k:b.S[k] for k in ("workspace","project","issue")})
        self.row = dict(actor=self.actor,scope="fixture",execution=op,review=self.s.review["id"],
                        review_sha="b"*64,status="eligible",action="recording.produce",
                        purpose="QA-AUDIO-01",candidate="c"*64)
        self.channel = self.dir,SSH,self.allowed,self.pin

    def request(self):
        return dict(context=r.context(self.s),issued=int(time.time()),nonce=r.secrets.token_hex(32))

    def reply(self,req):
        with patch.object(b.guard,"native_identity",return_value=(self.s.lead_run,"local-only")), \
             patch.object(b.guard,"request",return_value=self.row) as read:
            result = r.answer(self.s,req,self.seen,self.key)
            self.assertEqual(read.call_args.args[1]["mode"],"route_check")
        self.assertNotIn("local-only",str(result))
        return result

    def accept(self,req,reply):
        return r.receive(self.s,self.dir,req,time.monotonic(),reply,*self.channel[1:])

    def links(self):
        import transport416 as tx
        streams = []
        for _ in range(2):
            fd,out = os.pipe()
            streams.append((fd,os.fdopen(out,"wb",buffering=0)))
        def close():
            for fd,out in streams:
                out.close()
            for link in (mac,win):
                self.assertTrue(link.lost.wait(2))
            for fd,out in streams:
                os.close(fd)
        mac = tx.Link(streams[0][0],streams[1][1],self.seen,time.time()+20)
        win = tx.Link(streams[1][0],streams[0][1],self.dir,time.time()+20)
        self.addCleanup(close)
        return tx,mac,tx.Receiver(win,*self.channel[1:])

    def test_transport(self):
        tx,mac,win = self.links()
        with patch.object(b.guard,"native_identity",return_value=(self.s.lead_run,"local-only")), \
             patch.object(b.guard,"request",return_value=self.row), patch.object(r,"CHANNEL",win), \
             ThreadPoolExecutor() as pool:
            pending = pool.submit(tx.mac_one,mac,self.s,self.key)
            self.assertEqual(r.route(self.s),"eligible")
            pending.result(timeout=2)

    def test_revoke_before_use(self):
        tx,mac,win = self.links()
        with ThreadPoolExecutor() as pool:
            pending = pool.submit(win,self.s)
            req = mac.read(2)
            reply = self.reply(req)
            r.st.save(self.dir/"REVOKED",{})
            tx.send(mac.out,reply)
            with self.assertRaises(PermissionError):
                pending.result(timeout=2)

    def test_mac_revoke(self):
        tx,mac,win = self.links()
        r.st.save(self.seen/"REVOKED",{})
        with self.assertRaises(PermissionError):
            tx.mac_one(mac,self.s,self.key)

    def test_eof(self):
        tx,mac,win = self.links()
        mac.out.close()
        self.assertTrue(win.link.lost.wait(2))
        with self.assertRaises(PermissionError):
            win(self.s)

    def test_stop_revoke(self):
        import transport416 as tx
        policy = dict(verified=True,restricted=True,mode="forced",server_policy="d"*64)
        cfg = dict(side="mac",expires=self.s.key["expires"],channels={b.qa.PROFILE["channel"]:policy})
        self.s.protocol = b.digest(policy)
        session = dict(id=uid(),mode="forced",server_policy="d"*64,expires=cfg["expires"],
                       context=r.context(self.s),assignment=vars(self.s))
        (self.dir/"inputs").mkdir()
        (self.dir/"contract.json").write_bytes((b.qa.HOME/"contract.json").read_bytes())
        (self.dir/"owner"/session["id"]).mkdir(parents=True)
        r.st.save(self.dir/"inputs/session.json",session)
        path = self.dir/"transport.json"
        r.st.save(path,cfg)
        with patch.object(tx,"BINDING",sha256(path.read_bytes()).hexdigest()), patch.object(
                b,"HERE",self.dir), patch.object(b.qa,"HOME",self.dir), patch.object(
                b,"SELECTION",dict(operation=self.s.key["execution"])), patch.object(tx,"mac") as start:
            for action in ("stop","stop","revoke","revoke"):
                tx.run("mac",action)
            with self.assertRaises(PermissionError):
                tx.run("mac","start")
            start.assert_not_called()
            self.assertTrue((self.dir/"owner"/session["id"]/"REVOKED").is_file())

    def test_pinned_modes(self):
        import transport416 as tx
        for mode in ("forced","subsystem"):
            policy = dict(verified=True,restricted=True,mode=mode,server_policy="d"*64)
            if mode=="subsystem":
                policy["subsystem"]="audio-test"
            cfg = dict(channels={b.qa.PROFILE["channel"]:policy})
            args = tx.command(self.dir/"dummy",tx.protocol(cfg,policy))
            self.assertEqual("-s" in args,mode=="subsystem")
            self.assertEqual(args[-1],policy.get("subsystem","fanren-audio-request-v1"))
            for change in (dict(mode="other"),dict(server_policy="e"*64)):
                with self.assertRaises(PermissionError):
                    tx.protocol(cfg,dict(policy,**change))
            with self.assertRaises(PermissionError):
                tx.protocol(dict(channels={b.qa.PROFILE["channel"]:dict(policy,command="other")}),policy)
            policy["verified"]=False
            with self.assertRaises(PermissionError):
                tx.protocol(cfg,policy)

    def test_disabled_transport(self):
        import transport416 as tx
        for side in ("mac","win"):
            with self.assertRaises(PermissionError):
                tx.run(side,"start")
        args = tx.command(self.dir/"dummy",dict(mode="forced",verified=True))
        for flag in ("-oIdentityAgent=none","-oPubkeyAuthentication=no","-oProxyCommand=/usr/bin/false"):
            self.assertIn(flag,args)

    def test_transfer(self):
        with ThreadPoolExecutor() as pool:
            pending = pool.submit(r.exchange,self.s,self.channel)
            deadline = time.monotonic()+2
            while not list(self.dir.glob("*.ask")):
                self.assertLess(time.monotonic(),deadline)
                time.sleep(.01)
            ask, = self.dir.glob("*.ask")
            req = r.st.read(ask)
            reply = self.reply(req)
            r.st.save(ask.with_suffix(".part"),reply)
            ask.with_suffix(".part").rename(ask.with_suffix(".reply"))
            self.assertEqual(pending.result(timeout=5),"eligible")
            with self.assertRaises(FileExistsError):
                self.accept(req,reply)
            with self.assertRaises(FileExistsError):
                self.reply(req)

    def test_wrong_identity(self):
        for k in ("agent","lead","issue","task","specialist"):
            with patch.dict(self.actor,{k:uid()}),self.assertRaises(PermissionError):
                self.reply(self.request())
        self.s.lead_run = self.s.key["run"]
        with self.assertRaises(PermissionError):
            self.request()

    def test_changed_binding(self):
        req = self.request()
        reply = self.reply(req)
        for record,k in ((self.s.key,"job"),(self.s.key,"run"),(self.s.key,"execution"),
                         (self.s.origin,"candidate"),(self.s.review,"revision"),(self.s.claim,"version")):
            with patch.dict(record,{k:uid()}),self.assertRaises(PermissionError):
                self.accept(req,reply)
        with self.assertRaises(PermissionError):
            self.accept(self.request(),reply)

    def test_revoked_or_changed(self):
        for k,v in (("status","blocked"),("candidate","x"),("review_sha","x"),("scope","x")):
            with patch.dict(self.row,{k:v}),self.assertRaises(PermissionError):
                self.reply(self.request())

    def test_tamper(self):
        req = self.request()
        reply = self.reply(req)
        reply["result"]["status"]="writer_returned"
        with self.assertRaises(subprocess.CalledProcessError):
            self.accept(req,reply)

    def test_expiry(self):
        req = self.request()
        reply = self.reply(req)
        with patch.object(r.time,"time",return_value=req["issued"]+r.TTL),self.assertRaises(PermissionError):
            self.accept(req,reply)

    def test_no_stale_heartbeat(self):
        import state416 as st
        p = self.dir/"live"
        now = time.monotonic()
        st.pulse(p,self.s.key,now+.5)
        st.alive(p,self.s.key)
        with patch.object(st.time,"monotonic",return_value=now+1),self.assertRaises(PermissionError):
            st.alive(p,self.s.key)

    def test_disconnect(self):
        with self.assertRaises(PermissionError):
            r.exchange(self.s,self.channel)
        self.assertEqual(len(list(self.dir.glob("*.ask"))),1)
        with self.assertRaises(PermissionError):
            r.route(self.s)


if __name__=="__main__":
    unittest.main(argv=[sys.argv[0]],verbosity=2)
