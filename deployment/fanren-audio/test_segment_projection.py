"""Offline fixtures for an over-budget parent. No dispatch, native grants, model or real media."""
from hashlib import sha256
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import runpy
import sqlite3
import sys
from threading import Barrier
from unittest.mock import patch

import disabled_segments as sim
import first_cast
import first_compile
import first_episode as fe
import first_reference
import first_release
import test_first_reference as mixed
from test_first_episode import uid
import struct
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

import first_quota


def digest(raw):
    return sha256(raw).hexdigest()


def verify_projection(text, full_sha, parts):
    if digest(text.encode())!=full_sha or len(parts)!=2:
        raise ValueError("wrong frozen parent")
    offset=0
    raw=b""
    for p in parts:
        a,b=p["start"],p["end"]
        if a!=offset or not a<b<=len(text) or text[b-1]!="。":
            raise ValueError("not contiguous sentence boundaries")
        chunk=text[a:b].encode()
        if digest(chunk)!=p["sha256"]:
            raise ValueError("child changed")
        offset=b
        raw+=chunk
    if raw!=text.encode():
        raise ValueError("incomplete parent")
    return len(raw)


def splice(frames, expected):
    # Identity by the actual frame bytes, not by coincidentally matching durations.
    if [digest(chunk) for chunk in frames]!=expected:
        raise ValueError("incorrect frame sequence")
    if frames[1].endswith(b"\x00\x00"*2400) and frames[2].startswith(b"\x00\x00"*2400):
        raise ValueError("paired synthetic pauses")
    starts=[]
    raw=b""
    for chunk in frames:
        starts.append(len(raw)*1000//(2*24000))
        raw+=chunk
    return raw,starts


class SegmentFixture(unittest.TestCase):
    def test_mapping(self):
        text="甲"*73+"。"+"乙"*80+"。"
        original=digest(text.encode())
        left,right=[dict(start=a,end=b,sha256=digest(text[a:b].encode())) for a,b in ((0,74),(74,155))]
        self.assertEqual(verify_projection(text,original,[left,right]),len(text.encode()))
        for pair in ([right,left],[left,left],[left,dict(right,start=73)],
                     [left,dict(right,start=75)],[left,dict(right,end=154)]):
            with self.assertRaises(ValueError):
                verify_projection(text,original,pair)

    def test_two_calls_require_two_independent_records(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        key=dict(issue_id=str(uuid4()),workspace_id=str(uuid4()),project_id=str(uuid4()),
                 registration_id=str(uuid4()),grant_id=str(uuid4()),episode="09-01",
                 freeze_sha256="b"*64,text_sha256="a"*64,slot_id="T019_083_175")
        with self.assertRaisesRegex(ValueError,"whole turn"):
            first_quota.preview(root,key,first_quota.PRODUCE,180,first_quota.LIMITS)
        self.assertEqual(list(root.iterdir()),[])

    def test_synthetic_neighbors_and_cue_offsets(self):
        frames=[struct.pack("<h",i)*n for i,n in enumerate((24000,36000,48000,12000),1)]
        expected=list(map(digest,frames))
        before,left,right,after=frames
        raw,starts=splice(frames,expected)
        self.assertEqual(starts,[0,1000,2500,4500])
        self.assertEqual(raw,before+(left+right)+after)
        for damaged in ([before,right,left,after],[before,left,left,after],
                        [before,left,right[:-2],after],[before,left,after]):
            with self.assertRaises(ValueError):
                splice(damaged,expected)
        double=[before,left+bytes(4800),bytes(4800)+right,after]
        with self.assertRaisesRegex(ValueError,"pauses"):
            splice(double,list(map(digest,double)))


class SegmentAdmission(unittest.TestCase):
    def setUp(self):
        fixture = mixed.MixedReferenceTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        here = Path(__file__).resolve().parent
        pace = here if (here/"audio_pace_policy.py").exists() else here.parents[2]/"fanren-work"/"scripts"
        self.enterContext(patch.object(sys, "path", [str(pace), *sys.path]))
        writer = here/"guard_writer.py"
        self.operation = runpy.run_path(str(writer if writer.is_file() else here.parents[1]/"authorization/guard_writer.py"))["operation"]
        self.ctx = first_compile.context((here/"project-policy.json").read_bytes())
        self.inputs = fixture.inputs
        self.base = first_reference.runtime_input(self.inputs, fixture.compile()["甲"]["base"])
        self.base["turns"] = ["P019"]
        self.base["generation"]["max_new_tokens"] = 480
        self.contract = dict(fixture.contract, generation=self.base["generation"])
        self.spec = spec = dict(fixture.spec, enabled=False, count=58, roles=1,
                                pilot_turns=["P%03d"%i for i in range(1,8)])
        # Independent synthetic TSV, no production material or authorizations.
        del spec["reference_index"]
        tsv = ["\t".join("turn role direction source text sha256 voice_contract".split())]
        spoken, turns = b"", []
        self.text = "甲"*73+"，"*9+"。"+"乙"*80+"，"*11+"。"
        for n in range(1,59):
            key = "P%03d"%n
            text = self.text if n == 19 else "甲。"
            raw = text.encode()
            turns.append(dict(id=key, role="甲", source="fixture", line=n, start_byte=len(spoken),
                              end_exclusive=len(spoken)+len(raw), sha256=digest(raw)))
            spoken += raw+b"\n"
            tsv.append("\t".join([key,"甲","轻声","fixture",text,digest(raw),"UNVERIFIED"]))
        spec["tsv"] = fixture.put("test.tsv", ("\n".join(tsv)+"\n").encode())
        spec["spoken"] = fixture.put("test.txt", spoken)
        spec["mapping"] = fixture.put("test.json", dict(fixture.mapping, turns=turns, spoken_sha256=digest(spoken)))
        spec["freeze"] = fixture.put("fixture.json",dict(source=spec["tsv"], mapping=spec["mapping"]))
        self.div = d = sim.project(spec, self.inputs, "019", self.contract, self.ctx)
        slots = d["parts"] + [dict(slot=d["parent"],units=153)]
        group = dict(voice="base_fixed_reference/1", scope_id=uid(55),
                     units={x["slot"]["id"]:x["units"] for x in slots},
                     targets={x["slot"]["id"]:x["slot"]["sha256"] for x in slots})
        profile = dict(spec, groups={"C1":group}, grant={"id":uid(9)}, source_sha256=d["source"],
                       freeze_sha256=d["freeze"])
        self.cfg = dict(spec, episodes={fixture.issue:profile})
        self.whole = first_cast.binding(self.cfg,d["parent"]["id"])
        self.attempts = {(i,n):sim.subjects(self.cfg,d,i,n,self.base,self.operation)
                         for i in range(2) for n in range(3)}
        self.db = self.ledger()

    def ledger(self, **limits):
        db = sim.Rehearsal(self.div,self.attempts,dict(first_quota.LIMITS,**limits))
        self.addCleanup(db.tmp.cleanup)
        return db

    def whole_spend(self,db):
        return first_quota.reserve(db.folder,self.whole,first_quota.PRODUCE,180,first_quota.LIMITS)

    def count(self,db):
        with closing(sqlite3.connect(db.path)) as conn:
            return conn.execute("SELECT count(*),sum(seconds) FROM debits").fetchone()

    def test_compile_and_operation_binding(self):
        d = self.div
        self.assertFalse(d["execution_permitted"])
        self.assertEqual((d["count"],len(d["pilots"])), (58,7))
        self.assertNotIn("disabled_segments.py",first_release.EXTRA)
        self.assertEqual(d["parent"]["id"],"T019_000_175")
        self.assertEqual([p["byte_range"] for p in d["parts"]],[[0,249],[249,525]])
        self.assertEqual([p["plan"]["token_budget"]["required_tokens"] for p in d["parts"]],[291,318])
        self.assertEqual([p["plan"]["generation"]["max_new_tokens"] for p in d["parts"]],[405,443])
        self.assertEqual(len({op for a in self.attempts.values() for op in a[2:]}),12)
        for key in ("plan","byte_range","parent"):
            changed = deepcopy(d)
            if key=="parent":
                changed[key]["sha256"]="b"*64
            elif key=="plan":
                changed["parts"][0][key]["generation"]["max_new_tokens"]-=1
            else:
                changed["parts"][0][key][1]-=1
            old = self.attempts[0,0]
            new = sim.subjects(self.cfg,changed,0,0,self.base,self.operation)
            self.assertTrue(set(old[2:]).isdisjoint(new[2:]))
            self.attempts[0,0]=new
            with self.assertRaisesRegex(ValueError,"projection"):
                self.db.spend(0)
            self.attempts[0,0]=old
        for spec in (dict(self.spec,enabled=True),dict(self.spec,pilot_turns=["P019"])):
            with self.assertRaises(ValueError):
                sim.project(spec,self.inputs,"019",self.contract,self.ctx)

    def test_exclusive_both_orders_and_concurrent(self):
        db=self.db
        self.whole_spend(db)
        with self.assertRaisesRegex(ValueError,"whole"):
            db.spend(0)
        db=self.ledger()
        db.spend(0)
        with self.assertRaisesRegex(ValueError,"already charged"):
            self.whole_spend(db)
        for _ in range(5):
            db=self.ledger()
            start=Barrier(2)
            def run(whole):
                start.wait(timeout=5)
                try:
                    self.whole_spend(db) if whole else db.spend(0)
                    return 1
                except ValueError as exc:
                    if str(exc) not in ("whole or unknown debit","first recording already charged"):
                        raise
                    return 0
            with ThreadPoolExecutor(2) as pool:
                self.assertEqual(sum(pool.map(run,(True,False))),1)
            self.assertEqual(self.count(db),(1,180))

    def test_lost_ack_failed_second_and_recovery(self):
        db=self.db
        left,right=b"aa",b"bb"
        with self.assertRaises(ValueError):
            db.spend(1)
        a,b,_=db.spend(0)
        for args in ((0,0),(0,1),(1,0)):
            with self.assertRaises(ValueError):
                db.spend(*args)
        db.reconcile(a,b,"accepted",left)
        db.reconcile(a,b,"accepted",left)
        c,d,_=db.spend(1)
        with self.assertRaises(ValueError):
            db.reconcile(a,d,"accepted",right)
        with self.assertRaises(ValueError):
            db.spend(1,1)
        db.reconcile(c,d,"failed")
        with self.assertRaises(ValueError):
            db.merge([left,right])
        with self.assertRaises(ValueError):
            db.reconcile(c,d,"accepted",right)
        e,f,counts=db.spend(1,1)
        self.assertEqual(counts,dict(first=2,rework=1,calls=3,claims=3,gpu_seconds=540))
        db.reconcile(e,f,"accepted",right)
        self.assertEqual(db.merge([left,right]),left+right)
        for bad in ([left],[right,left],[left,left]):
            with self.assertRaises(ValueError):
                db.merge(bad)
        self.assertEqual(self.count(db),(3,540))

    def test_retry_cap_is_shared_and_episode_cap_rolls_back(self):
        db=self.db
        for i,n,state,pcm in [(0,0,"failed",None),(0,1,"accepted",b"aa"),
                              (1,0,"failed",None),(1,1,"failed",None)]:
            a,b,_=db.spend(i,n)
            db.reconcile(a,b,state,pcm)
        with self.assertRaisesRegex(ValueError,"parent retry limit"):
            db.spend(1,2)
        self.assertEqual(self.count(db),(4,720))
        for cap in (dict(first=1),dict(claims=1),dict(calls=1),dict(gpu_seconds=359)):
            db=self.ledger(**cap)
            a,b,_=db.spend(0)
            db.reconcile(a,b,"accepted",b"aa")
            with self.assertRaisesRegex(ValueError,"quota exhausted"):
                db.spend(1)
            self.assertEqual(self.count(db),(1,180))

    def test_missing_debit_or_wrong_operation_prevents_merge(self):
        for damage in ("DELETE FROM debits WHERE rowid=2",
                       "UPDATE simulated SET work_op='wrong' WHERE rowid=1",
                       "UPDATE debits SET body='other' WHERE rowid=1"):
            db=self.ledger()
            for i,pcm in enumerate((b"aa",b"bb")):
                claim,work,_=db.spend(i)
                db.reconcile(claim,work,"accepted",pcm)
            with closing(sqlite3.connect(db.path)) as conn, conn:
                conn.execute(damage)
            with self.assertRaises(ValueError):
                db.merge([b"aa",b"bb"])
            with self.assertRaises(ValueError):
                db.reconcile(claim,work,"accepted",pcm)

    def test_whole_if_fits_and_invalid_tsv_must_not_split(self):
        contract = dict(self.contract,generation=dict(self.contract["generation"],max_new_tokens=1024))
        with self.assertRaisesRegex(ValueError,"already fits"):
            sim.project(self.spec,self.inputs,"019",contract,self.ctx)
        path = self.inputs/self.spec["tsv"]["file"]
        path.write_bytes(path.read_bytes().replace("乙".encode(),"丁".encode(),1))
        with self.assertRaises(ValueError):
            sim.project(self.spec,self.inputs,"019",self.contract,self.ctx)

    def test_episode_totals_include_other_whole_turns(self):
        db=self.db
        for n in range(1,59):
            if n==19:
                continue
            whole=dict(self.whole,slot_id=f"T{n:03}_000_002",text_sha256=digest("甲。".encode()),
                       registration_id=uid(500+n))
            first_quota.reserve(db.folder,whole,first_quota.PRODUCE,180,db.limits)
            if n<=10:
                for k in range(2):
                    retry=dict(whole,registration_id=uid(700+n*2+k))
                    first_quota.reserve(db.folder,retry,first_quota.REWORK,180,db.limits)
        a,b,_=db.spend(0)
        db.reconcile(a,b,"accepted",b"aa")
        a,b,counts=db.spend(1)
        self.assertEqual(counts,dict(first=59,rework=20,calls=79,claims=79,gpu_seconds=14220))
        db.reconcile(a,b,"failed")
        with self.assertRaisesRegex(ValueError,"quota exhausted"):
            db.spend(1,1)
        self.assertEqual(self.count(db),(79,14220))
