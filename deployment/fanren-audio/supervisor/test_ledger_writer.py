from contextlib import nullcontext
import sqlite3
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4, uuid5, NAMESPACE_URL
from types import SimpleNamespace

from supervisor import ledger_writer as w


def uid():
    return str(uuid4())


class ServiceLedger(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(w.ws,"ROOT",root))
        folder=root/"clou179-1201"
        folder.mkdir()
        self.path=path=folder/"first-quota.sqlite3"
        with w.closing(sqlite3.connect(path)) as db:
            w.quota._schema(db)
        info=path.stat()
        issue=w.supervision.FIRST_ISSUE
        scope=dict(workspace_id=uid(),project_id=uid(),issue_id=issue,episode="12-01")
        slot="T001_000_001"
        reg=w.first_cast.registration_id(issue,"a"*64,slot,0)
        b=dict(scope,registration_id=reg,grant_id=uid(),preset="base_fixed_reference",
               freeze_sha256="a"*64,text_sha256="b"*64,slot_id=slot,maximum_attempts=1)
        scope.update(writer=uid(),freeze=dict(sha256="a"*64))
        receipt=uid()
        raw=w.canonical(dict(scope=scope,limits=w.quota.LIMITS,receipt_id=receipt,
            prior_count=0,prior_sha256=w.digest(b"[]"),ledger_id=[info.st_dev,info.st_ino],
            valid_until="2099-01-01T00:00:00+00:00"))
        (folder/"workspace.json").write_bytes(raw)
        self.enterContext(patch.object(w,"PIN",w.digest(raw)))
        coordinates=dict(run_id=uid(),window_id=uid(),dispatch_id=uid())
        self.id=identity=dict(issue_id=issue,registration_id=reg,owner_id=scope["writer"],slot_id=slot,
            resource=w.supervision.RESOURCE,run_id=coordinates["run_id"],window_id=coordinates["window_id"])
        self.history=dict(issue_id=issue,registration_id=reg,slot_id=slot,action=w.quota.PRODUCE)
        claim=w.first_pair.claim_only(b)
        op=str(uuid5(NAMESPACE_URL,"guard.operation/v1/"+w.digest(w.canonical([b["project_id"],"recording.claim",claim]))))
        self.key=dict(identity=identity,execution=op,action=w.quota.PRODUCE,generation_sha256=w.digest(b"{}"),
            intent_sha256=w.digest(w.canonical(dict(binding=b,execution=coordinates,subject=claim))))
        self.p=dict(service_acl=True,exclusive=True,identity=identity,coordinates=coordinates,
            binding=b,retry=0,generation={},claim_execution=op,receipt_id=receipt,
            reconciled_sha256=w.digest(path.read_bytes()),active_window=True,generation_eligible=True,
            capacity_checked=True,claim_eligible=True,claim_used=False)
        self.enterContext(patch.object(w.first_bridge,"SCHEDULER",SimpleNamespace(
            service_ledger_lock=lambda key,mode:nullcontext(self.p))))

    def test_spend_once(self):
        self.assertEqual(w.ledger_preview(self.id)["projected"]["claims"],1)
        w.ledger_transition(self.key,"preparing")
        with self.assertRaises(ValueError):
            w.ledger_transition(self.key,"debited")
        self.p.update(claim_used=True)
        w.ledger_transition(self.key,"debited")
        self.p.update(reconciled_sha256=w.digest(self.path.read_bytes()),phase="debited")
        with self.assertRaises(ValueError):
            w.ledger_transition(self.key,"debited")
        self.assertEqual(w.ledger_readback(self.key)["phase"],"debited")
        self.p.update(terminal_identity=self.id,job_complete=False,generation_used=True,settled=True)
        with self.assertRaises(ValueError):
            w.ledger_transition(self.key,"complete")
        self.p.update(job_complete=True)
        w.ledger_transition(self.key,"complete")
        self.p.update(identity=self.history)
        self.assertTrue(w.ledger_history(self.history)["latest"])

    def test_generation_joins_previous_pending_without_spend(self):
        import t001_carry as old
        from unittest.mock import patch
        w.ledger_transition(self.key,"preparing")
        self.p.update(claim_used=True)
        w.ledger_transition(self.key,"debited")
        original=self.path.read_bytes()
        before=self.p["coordinates"]
        new=dict(run_id=uid(),window_id=uid(),dispatch_id=uid())
        key=dict(self.id,run_id=new["run_id"],window_id=new["window_id"])
        self.key.update(identity=key)
        self.p.update(reconciled_sha256=w.digest(original),phase="debited",transfer=old.LINK,identity=key,
            terminal_identity=key,coordinates=new,job_complete=True,generation_used=True,settled=True)
        with patch.object(old,"KEY",self.id),patch.object(old,"LEDGER",w.digest(original)),patch.object(old,"PREVIOUS",before):
            with self.assertRaises(ValueError):
                w.ledger_transition(self.key,"debited")
            with patch.dict(before,dispatch_id=uid()),self.assertRaises(ValueError):
                w.ledger_readback(self.key)
            self.assertEqual(w.ledger_readback(self.key)["phase"],"debited")
            w.ledger_transition(self.key,"complete")
            self.p.update(phase="complete")
            self.assertEqual(w.ledger_readback(self.key)["phase"],"complete")
            self.assertEqual(self.path.read_bytes(),original)

    def test_block(self):
        for flag in ("active_window","capacity_checked","generation_eligible","exclusive","service_acl"):
            with patch.dict(self.p,{flag:False}), self.assertRaises(ValueError):
                w.ledger_transition(self.key,"preparing")
        with self.assertRaises(ValueError):
            w.ledger_transition(dict(self.key,execution=uid()),"preparing")
        (self.path.parent/"stop-new").touch()
        with self.assertRaises(ValueError):
            w.ledger_transition(self.key,"preparing")
        self.assertEqual(self.p["reconciled_sha256"],w.digest(self.path.read_bytes()))
