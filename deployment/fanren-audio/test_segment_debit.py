"""Real quota transactions with a private synthetic ledger only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4

import first_quota as q
from role_source import source_slot


class Debit(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.base = dict(episode="01-01", freeze_sha256="e"*64,
                         **{k+"_id":str(uuid4()) for k in ("issue","workspace","project","grant")})
        row = dict(speaker="甲",spoken_text="甲乙。丙丁。")
        self.slots = [source_slot("019", row, a, b) for a,b in [(0,3),(3,6),(0,6)]]

    def ticket(self,index):
        s=self.slots[index]
        b=dict(self.base,slot_id=s["id"],text_sha256=s["sha256"],registration_id=str(uuid4()))
        if index<2:
            b.update(units=2,segment=dict(parent=self.slots[2],projection="a"*64,slot=s,
                     sibling=self.slots[1-index],plan_sha256=str(index+1)*64,
                     units=2,byte_range=[index*9,index*9+9]))
        return deepcopy(b)

    def take(self,ticket,action=q.PRODUCE,**cap):
        return q.reserve(self.root,ticket,action,180,dict(q.LIMITS,**cap))

    def test_old_db_and_reconciliation(self):
        self.take(dict(self.ticket(2),slot_id="T020_000_006"))
        left=self.ticket(0)
        old=(self.root/"first-quota.sqlite3").read_bytes()
        q.preview(self.root,left,q.PRODUCE,180,q.LIMITS)
        self.assertEqual((self.root/"first-quota.sqlite3").read_bytes(),old)
        self.take(left)
        q.confirm(self.root,left,q.PRODUCE)
        with self.assertRaises(ValueError):
            q.confirm(self.root,self.ticket(0),q.PRODUCE)
        with self.assertRaises(ValueError):
            q.confirm(self.root,left,q.REWORK)
        for t in [left,self.ticket(0),self.ticket(2)]:
            with self.assertRaises(ValueError):
                self.take(t)
        with self.assertRaises(ValueError):
            self.take(dict(self.ticket(2),slot_id=left["slot_id"],text_sha256=left["text_sha256"]),q.REWORK)
        with self.assertRaises(ValueError):
            self.take(self.ticket(1),gpu_seconds=539)
        self.assertEqual(self.take(self.ticket(1))["calls"],3)

    def test_shared_parent_cap(self):
        with self.assertRaises(ValueError):
            self.take(self.ticket(1))
        for i in (0,1):
            self.take(self.ticket(i))
            retry=self.ticket(i)
            self.take(retry,q.REWORK)
            q.confirm(self.root,retry,q.REWORK)
        for i in (0,1):
            with self.assertRaises(ValueError):
                self.take(self.ticket(i),q.REWORK)

    def test_drift_and_gap(self):
        self.take(self.ticket(0))
        for key,value in (("projection","f"*64),("byte_range",[8,17]),("units",True)):
            b=self.ticket(1)
            b["segment"][key]=value
            with self.assertRaises(ValueError):
                self.take(b)
        for key in ("slot","parent","sibling"):
            b=self.ticket(1)
            b["segment"][key]["sha256"]="a"*64
            with self.assertRaises(ValueError):
                self.take(b)
        b=self.ticket(0)
        b["segment"]["plan_sha256"]="f"*64
        with self.assertRaises(ValueError):
            self.take(b,q.REWORK)

    def test_concurrent_and_whole_first(self):
        def run(i):
            try:
                self.take(self.ticket(i))
                return 1
            except ValueError:
                return 0
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(sum(pool.map(run,[0,2,0,2])),1)
        self.assertEqual(run(0)+run(2),0)
