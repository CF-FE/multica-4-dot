"""Offline only. No active release, authorization calls, Windows process or media."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

BASE = Path(__file__).resolve().parent
sys.path.insert(0,str(BASE))
import install_host416 as install
import state416 as st

if sys.argv[1]=="reserve":
    try:
        st.ISSUE,st.CONTRACT = sys.argv[3:5]
        st.LIMIT = int(sys.argv[5])
        st.reserve(Path(os.environ["TMPDIR"])/st.ISSUE,0,dict(execution=sys.argv[2]))
    except FileExistsError:
        sys.exit(3)
    sys.exit(0)

CLIENT,INPUT = [Path(p).resolve(strict=True) for p in sys.argv[1:]]


class TestHost(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.tree = Path(cls.tmp.name).resolve()/"program"
        cls.pin = install.aggregate(install.package())
        install.stage(cls.tree,CLIENT,cls.pin)
        from fixture_audio import fixture
        fixture(cls.tree.parent,INPUT)
        sys.path.insert(0,str(cls.tree))
        global h,o
        import host416 as h
        import owner416 as o

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        tmp = Path(t.name).resolve()
        env = patch.dict(os.environ,TMPDIR=str(tmp))
        env.start()
        self.addCleanup(env.stop)
        self.base = tmp/st.ISSUE
        self.base.mkdir(mode=0o700)
        st.initialize(self.base)
        self.op = str(uuid4())
        self.key = dict(execution=self.op)
        for module in (h,o):
            p = patch.multiple(module,HOME=self.base,OWNER=self.base/"owner",ROOT=self.base/"work")
            p.start()
            self.addCleanup(p.stop)

    def pending(self):
        with closing(st.database(self.base,True)) as db,db:
            db.execute("INSERT INTO attempts VALUES(0,?,?,NULL,NULL)",(self.op,'{"request":{}}'))

    def test_readback(self):
        self.assertEqual(install.verify(self.tree,self.pin),install.package())
        with self.assertRaises(FileExistsError):
            install.stage(self.tree,CLIENT,self.pin)
        with self.assertRaises(PermissionError):
            install.verify(self.tree,"0"*64)
        for fn in (h.connect,h.b.provider):
            with self.assertRaises(PermissionError):
                fn()
        proc = subprocess.run([sys.executable,"-I","-B","-S",self.tree/"owner416.py",self.op],
                              capture_output=True)
        self.assertNotEqual(proc.returncode,0)
        self.assertIn(b"PermissionError",proc.stderr)

    def test_client_disabled_in_full_package(self):
        q = h.b.qa
        with patch.object(q,"RELEASE",(str(self.tree/"qa416.py"), install.BRIDGE, None)):
            for verb in ("preflight","dispatch","receipt"):
                with self.assertRaises(subprocess.CalledProcessError):
                    q.bridge(verb,{"request":{"operation":self.op}})
        self.assertEqual(st.verify(self.base)["attempts"],0)

    def test_no_reinit_or_relocation(self):
        with self.assertRaises(FileExistsError):
            st.initialize(self.base)
        moved = self.base.with_name("another")
        moved.mkdir(mode=0o700)
        with self.assertRaises(PermissionError):
            st.initialize(moved)
        st.dbpath(self.base).rename(self.base/"held")
        with self.assertRaises(FileNotFoundError):
            st.verify(self.base)
        with self.assertRaises(FileExistsError):
            st.initialize(self.base)

    def test_concurrent_intent(self):
        self.pending()
        procs = [subprocess.Popen([sys.executable,"-I","-B","-S",__file__,"reserve",self.op,st.ISSUE,st.CONTRACT,str(st.LIMIT)]) for i in range(4)]
        self.assertEqual(sorted(p.wait(timeout=10) for p in procs),[0,3,3,3])
        self.assertEqual(st.read(self.base/"owner/0.intent"),self.key)

    def test_rollback(self):
        self.pending()
        for _ in range(2):
            row = install.rollback(self.base)
            self.assertTrue(row["unresolved"] and row["stopped"])
        with self.assertRaises(PermissionError):
            st.reserve(self.base,0,self.key)
        with closing(st.database(self.base,True)) as db,self.assertRaises(sqlite3.IntegrityError):
            db.execute("DELETE FROM attempts")

    def test_confirmed_not_reset(self):
        self.pending()
        with closing(st.database(self.base,True)) as db,db:
            db.execute("UPDATE attempts SET binding=?",('{"request":{},"job":"fixture"}',))
            db.execute("UPDATE attempts SET wav=?,receipt=?",("a"*64,"fixture"))
        result = install.rollback(self.base)
        self.assertEqual(result["used_confirmed"],1)
        self.assertTrue(result["unresolved"])
        with closing(st.database(self.base,True)) as db,self.assertRaises(sqlite3.IntegrityError):
            db.execute("UPDATE attempts SET wav=NULL")

    def test_owner_seals_on_missing_identity(self):
        from types import SimpleNamespace
        import time
        self.pending()
        s = SimpleNamespace(n=0, key=dict(self.key,expires=time.time()+120),owner=h.OWNER/"0")
        with self.assertRaises((TypeError,PermissionError)):
            o.Owner({},s).execute()
        self.assertTrue(st.verify(self.base)["stopped"])
        self.assertTrue((h.OWNER/(self.op+".unknown")).exists())
        self.assertEqual(len(list(h.OWNER.glob("*.audit"))),1)

    def test_unknown_sticks(self):
        self.pending()
        for _ in range(2):
            st.seal(self.base,self.key)
        self.assertEqual(st.read(h.OWNER/(self.op+".unknown"))["identity"],self.key)
        self.assertTrue(st.verify(self.base)["stopped"])
        with self.assertRaises(PermissionError):
            st.reserve(self.base,0,self.key)

    def test_rebuild_from_files(self):
        (self.base/"inputs/content.json").write_bytes(INPUT.read_bytes())
        b = h.b
        for name in ("QA-AUDIO-01.json","QA-AUDIO-01-acceptance-v1.json"):
            (self.base/"inputs"/("plan.json" if "acceptance" in name else "script.json")).write_bytes((INPUT.parent/name).read_bytes())
        cfg = dict(supervisor=str(uuid4()))
        grant = str(uuid4())
        directory = self.base/"inputs"/self.op
        directory.mkdir()
        slot = dict(turn_id="QA101",voice_version="Vivian",character_id="QA-A",
                    text_sha256=b.qa.ITEMS[0]["text_sha256"],contract_sha256=b.digest("fixture"))
        (directory/"contract").write_bytes(b.guard.canonical("fixture"))
        m = dict(scope="qa-only",script_sha256=b.qa.SCRIPT,episode_id=b.S["purpose"],
                 script_version="v1",slots=[slot])
        (directory/"manifest.json").write_bytes(b.guard.canonical(m))
        st.save(directory/"license.json",dict(issue=st.ISSUE,model=h.S["model"],preset="Vivian",
                local_only=True,fee=0,permitted=True,sha256=slot["contract_sha256"],expires=int(b.qa.DEADLINE)))
        subject = dict(workspace_id=b.S["workspace"],project_id=b.S["project"],issue_id=st.ISSUE,
                       grant_id=grant,resource="QA101")
        st.save(directory/"claim.json",subject)
        a = str(uuid4())
        scope = "native_"+a.replace("-","")
        st.save(directory/"origin.json",dict(**{k:b.S[k] for k in ("workspace","project","agent","issue")},
                action="recording.produce",purpose=b.S["purpose"], reviewer=b.S["reviewer"],
                independent=True,auto_bound=True,adapter="external_effect",id=scope,decision_id=scope,
                authorization_source=a,candidate=b.digest([self.op]),executions=[self.op],
                subjects=[subject],max_uses=1,valid_until="2027-01-02T14:10:00Z"))
        st.save(directory/"review.json",dict(reviewer=b.S["reviewer"],issue=st.ISSUE,decision="passed",
                subject_sha256=b.digest(subject),revision=1))
        req = dict(schema="fanren.audio-request/v1",action="first",operation=self.op,
                   turns=[dict(slot,variant="v1",prior_sha256=None)],script_sha256=b.qa.SCRIPT,
                   acceptance_sha256=b.qa.PLAN,manifest_sha256=b.digest(m))
        _,unit = b.material(dict(request=req,scope=b.S,action="recording.produce",direction="自然提议"))
        st.save(directory/"ticket.json",dict(slot=0,manifest_sha256=b.digest(m),issue=st.ISSUE,
                agent=b.S["agent"],supervisor=cfg["supervisor"],grant=grant,params_sha256=b.digest(unit),
                lead_run=str(uuid4()),run=str(uuid4()),job=str(uuid4()),expires=int(b.qa.DEADLINE)))
        s = h.load(self.op,cfg)
        self.assertEqual(s.binding["request"],req)
        with self.assertRaises(PermissionError):
            h.lookup(s)
        (directory/"contract").write_bytes(b"changed")
        with self.assertRaises(PermissionError):
            h.load(self.op,cfg)


if __name__=="__main__":
    unittest.main(argv=[sys.argv[0]],verbosity=2)
