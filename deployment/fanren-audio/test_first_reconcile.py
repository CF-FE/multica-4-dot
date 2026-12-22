"""Synthetic receipts only, no model, dispatch or native calls."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import sys

from first_episode import canonical, digest
from first_reconcile import reconcile
import test_segment_debit


class TestReconcile(TestCase):
    def setUp(self):
        d = test_segment_debit.Debit()
        self.addCleanup(d.doCleanups)
        d.setUp()
        plan = dict(test=True)
        b = d.ticket(0)
        b["segment"]["plan_sha256"]=digest(canonical(plan))
        d.take(b)
        self.pending=d.root/"first-claim.pending.json"
        ex = {k:str(uuid4()) for k in ("run_id","window_id","dispatch_id")}
        c = dict(resource=b["slot_id"],operation_id="fixture",version="2"*64,
                 **{k:b[k] for k in ("issue_id","workspace_id","project_id","grant_id")})
        self.subject=dict(c,version="3"*64)
        self.item=SimpleNamespace(root=d.root,folder=d.root,claim=d.root,slot=b["slot_id"],
            action_key=lambda:"fixture",recording_action="recording.produce",binding=b,
            pending_path=lambda:self.pending,claim_subject=lambda:c)
        (d.root/"attempt.json").write_bytes(canonical(dict(ticket=dict(b,**ex),generation_plan=plan,
                          job_id="fixture",worker_grant_id=b["grant_id"])))
        self.pending.write_bytes(canonical(dict(binding=b,execution=ex,subject=c)))
        self.obs=dict(run_id=ex["run_id"],registration_id=b["registration_id"],slot_id=b["slot_id"],
            job_id="fixture",terminal_sha256="9"*64,request_sha256="8"*64,status="failed",
            job=dict(pid=12,actual_exit_code=1,own_job_active_processes_after=0))
        self.receipts={op:dict(action=op,scope="fixture",decision="test",execution=str(uuid4()),
            task=ex["run_id"],used="stamp",status="writer_returned") for op in ("recording.claim","recording.produce")}
        guard=SimpleNamespace(operation=lambda op,s,p:self.receipts[op]["execution"])
        self.enterContext(patch.dict(sys.modules,guard_writer=guard))

    def check(self):
        before={p:p.read_bytes() for p in self.item.root.iterdir()}
        result=reconcile(self.item,self.subject,self.obs,lambda op,key:self.receipts[op])
        self.assertFalse(result["execution_permitted"] or result["retry_permitted"])
        self.assertEqual(before,{p:p.read_bytes() for p in self.item.root.iterdir()})
        return result["status"]

    def test_failed_and_late_ack(self):
        self.assertEqual(self.check(),"failed_verified")
        self.obs.update(status="complete",sha256="b"*64,wav_sha256="b"*64)
        self.obs["job"]["actual_exit_code"]=0
        for change in ({"status":"unknown"},{"task":str(uuid4())},{"used":None}):
            with patch.dict(self.receipts["recording.produce"],change):
                self.assertEqual(self.check(),"output_guard_unconfirmed")
        self.assertEqual(self.check(),"output_verified")

    def test_pending_and_unmatched_job(self):
        with patch.dict(self.obs["job"],own_job_active_processes_after=1):
            self.assertEqual(self.check(),"in_flight")
        with patch.dict(self.obs,run_id=str(uuid4())):
            self.assertEqual(self.check(),"unknown")
        with patch.dict(self.obs,wav_sha256="f"*64):
            self.assertEqual(self.check(),"unknown")
        self.pending.write_bytes(b"{}")
        self.assertEqual(self.check(),"unknown")

    def test_consumed_claim_before_attempt(self):
        self.item.claim = self.item.root/"missing-claim"
        claim = self.receipts["recording.claim"]
        claim["status"]="unknown"
        for debited in (True,None):
            if debited is None:
                self.item.folder=self.item.root/"missing-ledger"
            calls=[]
            def lookup(op,key):
                calls.append((op,key))
                return claim
            pending=self.pending.read_bytes()
            result=reconcile(self.item,None,None,lookup)
            self.assertEqual(calls,[("recording.claim",claim["execution"])])
            self.assertTrue(result["recording.claim"]["used"])
            self.assertFalse(result["recording.claim"]["returned"])
            self.assertIs(result["debited"],debited)
            self.assertEqual(result["status"],"unknown")
            self.assertIn("attempt",result["missing"])
            self.assertFalse(result["execution_permitted"] or result["retry_permitted"])
            self.assertEqual(self.pending.read_bytes(),pending)

    def test_native_uses_only_persisted_subject_and_receipts(self):
        from first_reconcile import native,load
        from datetime import datetime,timezone
        g=sys.modules["guard_writer"]
        b=self.item.binding
        task=self.obs["run_id"]
        self.item.execution=dict(run_id=task)
        self.item.observed=lambda:self.obs
        self.item.clock=lambda:datetime(2026,12,21,tzinfo=timezone.utc)
        self.item.spec=dict(b,valid_from="2026-12-20T00:00:00Z",valid_until="2027-01-01T00:00:00Z",
                            writer=str(uuid4()))
        actor=dict(agent=self.item.spec["writer"],task=task,
                   **{k:b[k+"_id"] for k in ("workspace","project","issue")})
        g.resolve=lambda op:(actor,"fixture",[dict(actor,adapter="external_effect",action=op,
                        executions=[self.receipts[op]["execution"]],id="fixture",decision_id="test")])
        calls=[]
        def request(token,payload):
            self.assertEqual(payload["mode"],"receipt")
            calls.append(payload["execution"])
            return next(v for v in self.receipts.values() if v["execution"]==payload["execution"])
        g.request=request
        self.assertIn("generation_subject",native(self.item)["missing"])
        path=self.item.claim/"attempt.json"
        path.write_bytes(canonical(dict(load(path.read_bytes()),generation_subject=self.subject)))
        self.assertEqual(native(self.item)["status"],"failed_verified")
        self.assertEqual(len(calls),3)
        self.assertTrue(self.pending.exists())

    def test_pending_metadata_even_after_original_window(self):
        import first_cast as fc
        import first_quota as q
        import first_reconcile as recon
        import tempfile
        import json
        guard=sys.modules["guard_writer"]
        uid=lambda:str(uuid4())
        actor=dict(task=uid(),agent=uid(),project=uid(),workspace=uid(),issue=uid())
        spec=dict(issue_id=actor["issue"],workspace_id=actor["workspace"],project_id=actor["project"],
                  writer=actor["agent"],episode="12-01",directory="clou179-1201",issue_number=179,
                  tsv=dict(sha256="f"*64),freeze=dict(sha256="a"*64),grant_id=uid(),
                  valid_from="2000-01-01T00:00:00Z",valid_until="2100-01-01T00:00:00Z")
        task=uid()
        for part in (False,True):
            with tempfile.TemporaryDirectory() as tmp, patch.object(fc,"installed",return_value=spec), \
                    patch.object(fc.role_cast,"ROOT",Path(tmp).resolve()), \
                    patch.object(fc.EpisodeCast,"__init__",side_effect=AssertionError("window reopened")):
                folder=fc.role_cast.ROOT/spec["directory"]
                folder.mkdir()
                b=dict(self.item.binding)
                if not part:
                    b.pop("segment")
                    b["slot_id"]="T001_000_088"
                else:
                    spec["segments"]=dict(projection=b["segment"]["projection"])
                slot=b["slot_id"]
                b.update({k:spec[k] for k in ("workspace_id","project_id","issue_id","episode","grant_id")})
                b.update(preset="base_fixed_reference",source_sha256="f"*64,freeze_sha256="a"*64,
                         registration_id=fc.registration_id(actor["issue"],"a"*64,slot,0))
                item=object.__new__(fc.EpisodeCast)
                item.slot,item.binding=slot,b
                doc=dict(binding=b,execution=dict(run_id=task,dispatch_id=uid(),window_id=uid()),subject=item.claim_subject())
                path=folder/"first-claim.pending.json"
                path.write_bytes(canonical(doc))
                op=self.receipts["recording.claim"]["execution"]
                rule=dict(actor,action="recording.claim",executions=[op],adapter="external_effect",id="s",decision_id="d")
                guard.resolve=lambda _:(actor,"fixture",[rule])
                def request(token, query):
                    self.assertEqual(query,dict(mode="receipt",scope="s",task=actor["task"],execution=op))
                    return dict(query,task=task,used=True,status="writer_returned",decision="d",action="recording.claim")
                guard.request=request
                def inspect():
                    return recon.pending_history(actor["issue"],slot,0,actor["task"])
                self.assertIsNone(inspect()["debited"])
                q.reserve(folder,b,q.PRODUCE,180,q.LIMITS)
                result=inspect()
                self.assertTrue(result["debited"] and result["writer_returned"])
                self.assertFalse(result["output_verified"] or result["execution_permitted"] or result["retry_permitted"])
                self.assertEqual(path.read_bytes(),canonical(doc))
                with self.assertRaises(ValueError):
                    recon.pending_history(actor["issue"],slot,1,actor["task"])

                # The managed branch must work without the caller opening a ledger.
                with patch.object(recon,"FIRST_ISSUE",actor["issue"]), \
                        patch.object(fc,"work_root",side_effect=AssertionError), \
                        patch.object(recon,"confirm",side_effect=AssertionError), \
                        patch("first_supervision.source") as service:
                    def response(key):
                        return dict(key=key,binding_sha256=digest(canonical(b)),
                                    pending=doc,latest=False,debited=False)
                    service.return_value.ledger_history.side_effect=response
                    before=inspect()
                    self.assertEqual(before["status"],"claim_used")
                    self.assertTrue(before["quota_unconfirmed"])
                    service.return_value.ledger_history.side_effect=lambda k:dict(response(k),debited=True)
                    self.assertTrue(inspect()["debited"])
                    service.side_effect=ValueError("no provider")
                    with self.assertRaisesRegex(ValueError,"no provider"):
                        inspect()
