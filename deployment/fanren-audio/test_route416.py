"""Offline fixture: real OpenSSH signatures; no real identities, endpoints or keys."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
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
        install.stage(root/"program",CLIENT,INPUT,install.aggregate(install.package()))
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
