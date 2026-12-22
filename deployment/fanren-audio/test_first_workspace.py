from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import first_quota as quota
import first_workspace as ws
import first_cast as fc
import os
from uuid import uuid5, NAMESPACE_URL


def uid():
    return str(uuid4())


class Workspace(TestCase):
    def setUp(self):
        self.base=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(ws,"ROOT",self.base))
        self.enterContext(patch.dict(ws.TRUSTED,clear=True))
        self.acl=self.enterContext(patch.object(ws,"_secure"))
        scope=dict(workspace_id=uid(),project_id=uid(),issue_id=uid(),episode="09-01",version="v1",
                   writer=uid(),writer_runtime=uid(),lead=uid(),directory="clou900-0901",freeze=dict(sha256="a"*64))
        self.spec=dict(scope,issue_number=900,reviewer=uid(),limits=dict(quota.LIMITS),
                       enabled=True,valid_until="2099-01-01T00:00:00Z")
        self.folder=self.base/scope["directory"]
        self.folder.mkdir()
        self.path=self.folder/"first-quota.sqlite3"
        self.ticket=dict(scope,slot_id="T001_000_002",freeze_sha256="a"*64,text_sha256="b"*64,
                         registration_id=uid(),grant_id=uid())
        quota.reserve(self.folder,self.ticket,quota.PRODUCE,180,quota.LIMITS)
        with closing(sqlite3.connect(self.path)) as db:
            rows=db.execute("SELECT "+ws.COLUMNS+",NULL FROM debits ORDER BY rowid").fetchall()
        info=self.path.stat()
        self.note=dict(schema="fanren.workspace/v1",root=str(self.base),scope=scope,maintainer=uid(),
                       receipt_id=uid(),reconciliation_sha256="a"*64,exclusive=True,in_flight=False,
                       unknown=False,old_writer_disabled=True,valid_until=self.spec["valid_until"],
                       prior_count=len(rows),prior_sha256=ws.digest(ws.canonical(rows)),
                       ledger_id=[info.st_dev,info.st_ino])

        self.proof=dict(receipt_id=self.note["receipt_id"],settled_others=True,exclusive=True,
                        old_writer_disabled=True,current=None,debits=[])
        self.provider=self.enterContext(patch.object(ws,"supervisor_snapshot",return_value=self.proof))
        b=dict(self.ticket,preset="base_fixed_reference",registration_id=fc.registration_id(
            self.spec["issue_id"],"a"*64,self.ticket["slot_id"],1))
        self.spec.update(dispatch_pins={b["slot_id"]:fc.slot_pin(b)},grant_id=b["grant_id"])
        obj=object.__new__(fc.EpisodeCast)
        obj.binding,obj.slot=b,b["slot_id"]
        self.subject=obj.claim_subject()
        key=ws.digest(ws.canonical([self.spec["project_id"],"recording.claim",self.subject]))
        self.next=dict(binding=b,retry=1,execution=str(uuid5(NAMESPACE_URL,"guard.operation/v1/"+key)),
                       claim_committed=True)

    def append(self):
        quota.reserve(self.folder,self.next["binding"],quota.REWORK,180,quota.LIMITS)
        with closing(sqlite3.connect(self.path)) as db:
            row=db.execute("SELECT "+ws.COLUMNS+",NULL FROM debits WHERE rowid=2").fetchone()
        self.proof["debits"].append(dict(self.next,row_sha256=ws.digest(ws.canonical(row))))

    def pin(self,**changes):
        raw=ws.canonical(dict(self.note,**changes))
        (self.folder/"workspace.json").write_bytes(raw)
        ws.TRUSTED[self.spec["issue_id"]]=ws.digest(raw)

    def test_pin_and_append_then_stop(self):
        with self.assertRaises(ValueError):
            ws.root(self.spec)
        self.pin()
        self.assertEqual(ws.root(self.spec),self.base)
        self.append()
        self.assertEqual(ws.root(self.spec),self.base)
        (self.folder/"stop-new").touch()
        with self.assertRaises(ValueError):
            ws.root(self.spec)
        self.assertEqual(ws.root(self.spec,history=True),self.base)

    def test_missing_ledger_is_not_bootstrapped(self):
        self.pin()
        self.path.rename(self.path.with_suffix(".old"))
        with self.assertRaises(FileNotFoundError):
            ws.root(self.spec)
        self.assertFalse(self.path.exists())
        self.path.touch()
        with self.assertRaises(ValueError):
            ws.root(self.spec)

    def test_prior_debit_tamper(self):
        self.pin()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("UPDATE debits SET seconds=1")
        with self.assertRaises(ValueError):
            ws.root(self.spec)

    def test_handoff_and_acl_fail_closed(self):
        for change in (dict(old_writer_disabled=False),dict(in_flight=True),dict(unknown=True),
                       dict(exclusive=False),dict(valid_until="1999-01-01T00:00:00Z"),
                       dict(maintainer=self.spec["writer"]),dict(root="D:/fanren-workspace")):
            self.pin(**change)
            with self.assertRaises(ValueError):
                ws.root(self.spec)
        self.pin()
        with self.assertRaises(ValueError):
            ws.root(dict(self.spec,version="v2"))
        self.acl.side_effect=PermissionError()
        with self.assertRaises(PermissionError):
            ws.root(self.spec)

    def test_suffix_and_schema_tamper(self):
        self.pin()
        self.append()
        for sql in ("UPDATE debits SET seconds=1 WHERE rowid=2","DELETE FROM debits WHERE rowid=2",
                    "ALTER TABLE debits ADD COLUMN foreign_claim TEXT"):
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute("BEGIN")
                db.execute(sql)
                db.commit()
            with self.assertRaises(ValueError):
                ws.root(self.spec)
            if "seconds" in sql:
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute("UPDATE debits SET seconds=180 WHERE rowid=2")
            elif "DELETE" in sql:
                self.proof["debits"].clear()
                self.append()

    def test_own_pending_only(self):
        self.pin()
        coords=dict(run_id=uid(),dispatch_id=uid(),window_id=uid())
        self.enterContext(patch.dict(os.environ,MULTICA_TASK_ID=coords["run_id"],MULTICA_AGENT_ID=self.spec["writer"]))
        (self.folder/"first-claim.pending.json").write_bytes(ws.canonical(dict(
             binding=self.next["binding"],subject=self.subject,execution=coords)))
        with self.assertRaises(ValueError):
            ws.root(self.spec)
        self.proof["current"]=current=dict(self.next,coordinates=coords,phase="preparing",claim_committed=False)
        self.assertEqual(ws.root(self.spec),self.base)
        current.update(phase="claim_committed",claim_committed=True)
        self.assertEqual(ws.root(self.spec),self.base)
        self.append()
        with self.assertRaises(ValueError):
            ws.root(self.spec)
        current.update(phase="debited")
        self.assertEqual(ws.root(self.spec),self.base)
        with patch.dict(os.environ,MULTICA_TASK_ID=uid()), self.assertRaises(ValueError):
            ws.root(self.spec)
        with patch.dict(current,execution=uid()), self.assertRaises(ValueError):
            ws.root(self.spec)

    def test_unavailable_provider(self):
        self.pin()
        self.provider.side_effect=ValueError("offline")
        with self.assertRaises(ValueError):
            ws.root(self.spec)
        self.assertEqual(ws.root(self.spec,history=True),self.base)
