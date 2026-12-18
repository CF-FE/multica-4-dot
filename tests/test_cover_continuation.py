"""Run the real designer gate and slot transaction with an isolated thread."""
from contextlib import nullcontext
from hashlib import sha256
import runpy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from uuid import uuid4

from decision_loop import cover


class Cover(unittest.TestCase):
    def setUp(self):
        path=Path(__file__).resolve().parents[1]/"deployment/fanren-cover/test_handoff.py"
        self.enterContext(patch.object(sys,"path",[str(path.parent),*sys.path]))
        self.case=case=runpy.run_path(str(path))["Handoff"]()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.approve()
        h=self.h=case.h
        dispatch=h.attempt()["dispatch"]
        h.agent=case.artist
        h.parent=dispatch
        h.run=str(uuid4())
        self.cycle=cycle=sys.modules["cycle"]
        self.inputs=dict(source=h.source,dispatch=dispatch,release="b"*64)
        self.execution=str(uuid4())
        row=h.slots.get(h.source)
        subject=cycle.claim_subject(row)
        self.guard=g=Mock()
        g.plan=dict(inputs_sha=cycle.digest(self.inputs))
        g.execution=self.execution
        g.rt.context=SimpleNamespace(agent_id=h.agent,issue_id=h.issue,run_id=h.run,parent_id=dispatch)
        g.operation.side_effect=lambda a,s,p:self.execution if s==subject else "wrong"
        g.run_protected.side_effect=lambda a,s,e:e()
        g.receipt.return_value=dict(task=h.run,status="writer_returned")
        self.enterContext(patch.object(cover,"_load",side_effect=lambda *_:nullcontext((h,cycle))))
        self.args=("cover.claim",self.inputs,self.execution,g)

    def test_resume_and_lost_response(self):
        with self.assertRaises(PermissionError):
            cover.reconcile(*self.args)
        def lost(a,s,e):
            e()
            raise TimeoutError()
        self.guard.run_protected.side_effect=lost
        with self.assertRaises(TimeoutError):
            cover.execute(*self.args)
        proof=cover.reconcile(*self.args)
        self.assertEqual(cover.execute(*self.args),proof)
        self.guard.run_protected.assert_called_once()
        self.case.guard.assert_not_called()
        self.guard.receipt.return_value["task"]=str(uuid4())
        with self.assertRaises(PermissionError):
            cover.reconcile(*self.args)

    def test_lead_followup(self):
        h=self.h
        trigger=self.case.note(str(uuid4()),self.case.lead,"followup")
        trigger.update(issue_id=h.issue)
        self.guard.rt.context.parent_id=h.parent=trigger["id"]
        with patch.dict(trigger,author_id=self.case.artist),self.assertRaises(PermissionError):
            cover.execute(*self.args)
        cover.execute(*self.args)
        row=h.slots.get(h.source)
        self.assertEqual((row["dispatch"],row["claimant"]),(self.inputs["dispatch"],h.run))

    def test_decline(self):
        h=self.h
        for field in ("agent","parent"):
            with patch.object(h,field,str(uuid4())),self.assertRaises(PermissionError):
                cover.execute(*self.args)
        self.guard.run_protected.side_effect=PermissionError()
        with self.assertRaises(PermissionError):
            cover.execute(*self.args)
        self.assertEqual(h.slots.get(h.source)["state"],"posted")
