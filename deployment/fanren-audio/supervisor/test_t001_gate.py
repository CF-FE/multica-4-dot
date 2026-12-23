import json
import os
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from supervisor import t001_gate as gate


class Gate(TestCase):
    def setUp(self):
        self.run=str(uuid4())
        self.rows=[]
        for action,question in gate.QUESTIONS.items():
            op,candidate=gate.first_pair.T001_CANDIDATES[action]
            self.rows.append(dict(question=question,action=action,execution=op,candidate=candidate,
                                  valid=True,review=str(uuid4()),task=None,used=None,committed=None,reported=None))

    def test_reported_parent_only(self):
        import t001_carry as old
        a,b=self.rows
        a.update(task=old.RUN,used="yes",committed=a["execution"],reported=old.RUN)
        gate.check_phase(self.rows,self.run,"launch",carry=True)
        with patch.dict(a,task=self.run),self.assertRaises(ValueError):
            gate.check_phase(self.rows,self.run,"launch",carry=True)
        b.update(task=self.run,used="yes",committed=b["execution"])
        for stage in ("launch","complete"):
            with self.assertRaises(ValueError):
                gate.check_phase(self.rows,self.run,stage,carry=True)
        b["reported"]=self.run
        gate.check_phase(self.rows,self.run,"complete",carry=True)
        with self.assertRaises(ValueError):
            gate.check_phase(self.rows,self.run,"launch",carry=True)

    def test_order(self):
        claim,produce=self.rows
        gate.check_phase(self.rows,self.run,"preparing")
        claim.update(task=self.run,used="2026-12-22",committed=claim["execution"])
        gate.check_phase(self.rows,self.run,"debited")
        with self.assertRaises(ValueError):
            gate.check_phase(self.rows,self.run,"launch")
        claim["reported"]=self.run
        gate.check_phase(self.rows,self.run,"launch")
        with self.assertRaises(ValueError):
            gate.check_phase(self.rows,str(uuid4()),"launch")
        produce.update(task=self.run,used="2026-12-22",committed=produce["execution"],reported=self.run)
        gate.check_phase(self.rows,self.run,"complete")
        for stage in ("launch","preparing","debited"):
            with self.assertRaises(ValueError):
                gate.check_phase(self.rows,self.run,stage)

    def test_reject_unconfirmed_and_prepared(self):
        for row in self.rows:
            for change in [dict(task=self.run),dict(valid=False),dict(review=None),dict(question=str(uuid4())),
                           dict(candidate="b"*64),dict(execution=str(uuid4()))]:
                with patch.dict(row,change),self.assertRaises(ValueError):
                    gate.check_phase(self.rows,self.run,"preparing")
        for rows in ([],self.rows[:1],self.rows*2,[self.rows[0]]*2):
            with self.assertRaises(ValueError):
                gate.check_phase(rows,self.run,"preparing")

    @skipUnless(os.name=="posix","original scheduler")
    def test_live_handoff_and_dispatch_share_one_lock(self):
        import test_first_window as fixture
        h=fixture.Handoff()
        self.addCleanup(h.doCleanups)
        h.setUp()
        slot="T001_000_089"
        spec=dict(enabled=True,dispatch_pins={slot:"b"*64},freeze=dict(sha256="a"*64),
                  writer=h.coords["owner_id"],writer_runtime=fixture.uid(8),
                  **{k:h.coords[k] for k in ("grant_id","workspace_id","project_id","issue_id")})
        h.coords.update(gate.first_cast.dispatch_fields(spec,slot,0,self.run))
        window=h.send()["window_id"]
        coords=dict(h.coords,window_id=window)
        dispatch=fixture.uid(503)
        h.proof=[h.native.comment(dispatch,None,"/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(coords,sort_keys=True),
                                  issue_id=spec["issue_id"])]
        card=dict(assignee_id=spec["writer"],assignee_type="agent",status="in_progress",blocked_count=0)
        def read(*args):
            if "--roots-only" in args:
                return [dict(h.native.rows[0],reply_count=len(h.native.rows)+1)]
            return h.read(*args)
        self.enterContext(patch.object(gate,"TARGET",gate.digest(gate.canonical(spec))))
        self.enterContext(patch.object(gate.first_cast,"current_project",return_value=card))
        self.enterContext(patch.object(gate.first_cast,"attest"))
        self.enterContext(patch.object(gate.first_guard,"confirm"))
        self.enterContext(patch.object(gate.first_guard,"schedule_index",side_effect=lambda _:h.index()))
        self.enterContext(patch.object(gate,"receipts",return_value=self.rows))
        def check():
            with gate.observe(read,spec,self.run,window,dispatch,"preparing") as proof:
                self.assertEqual(proof["coords"],coords)
                with self.assertRaises(BlockingIOError),gate.role_window.claim_lock(wait=False):
                    self.fail("lock released before observer returned")
        check()
        with patch.dict(h.proof[0],source_task_id=str(uuid4())),self.assertRaises(ValueError):
            check()
        with patch.dict(self.rows[1],task=self.run),self.assertRaises(ValueError):
            check()
        h.native.clock+=gate.role_window.WINDOW
        with self.assertRaises(ValueError):
            check()
        h.relay.assert_called_once()

    def test_before_claim_and_once_only(self):
        from supervisor import job_observer
        from unittest.mock import Mock
        import test_first_provider as native
        fixture=native.Access()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        key=fixture.key
        key.update(slot_id="T001_000_089",registration_id="8de1d7bf-e68c-50f0-a4c6-b01f7c79b41f")
        service,client=fixture.service,fixture.client
        client.reserve_start(key)
        with self.assertRaises(ValueError):
            client.before_claim(key,"preparing")
        with self.assertRaises(ValueError):
            native.s.seal(fixture.data.db,key)
        kernel=self.enterContext(patch.object(job_observer,"_Kernel")).return_value
        kernel.sample.return_value=(42,None,1,1)
        child=dict(pid=42,parent=10,session=2,created=80,image="fixed",thread=44)
        inspect=Mock(return_value=dict(child,threads=1,state="Wait",reason="Suspended"))
        permit=Mock(side_effect=OSError("lost reply"))
        job=job_observer.AttendedJob(key,11,12,42,None,expected=child,
                inspect_process=inspect,send_permit=permit,
                read_stage=lambda k,stage:dict(coords=k,stage=stage,receipts=self.rows))
        service.attended_job=service.observe=job
        self.assertEqual(client.before_claim(key,"preparing"),dict(identity=key,stage="preparing"))
        claim=self.rows[0]
        with self.assertRaises(ValueError):
            client.before_claim(key,"prepared")
        claim.update(task=key["run_id"],reserved=True)
        for diff in (dict(task=str(uuid4())),dict(reserved=False),dict(used="spent")):
            with patch.dict(claim,diff),self.assertRaises(ValueError):
                client.before_claim(key,"prepared")
        for diff in (dict(thread=55),dict(state="Running"),dict(pid=43),dict(image="changed")):
            with patch.dict(inspect.return_value,diff),self.assertRaises(ValueError):
                client.before_claim(key,"prepared")
        with patch.object(kernel,"sample",side_effect=OSError),self.assertRaises(OSError):
            client.before_claim(key,"prepared")
        client.before_claim(key,"prepared")
        with self.assertRaises(ValueError):
            client.launch(key)
        claim.update(used="spent",committed=claim["execution"],reserved=False)
        with self.assertRaises(ValueError):
            client.launch(key)
        claim.update(reported=key["run_id"])
        with self.assertRaises(OSError):
            client.launch(key)
        with self.assertRaises(ValueError):
            client.before_claim(key,"prepared")
        with self.assertRaises(ValueError):
            client.launch(key)
        self.assertEqual(client.readback(key),dict(branch="start",pending=True))
        permit.assert_called_once_with(key,child)
        fixture.run.assert_not_called()

    def test_child_only_after_release_and_exact_tree(self):
        from supervisor import job_observer
        from unittest.mock import Mock
        kernel=self.enterContext(patch.object(job_observer,"_Kernel")).return_value
        kernel.sample.return_value=(42,None,1,1)
        identity=dict(run_id=self.run,owner_id="writer",issue_id="issue",window_id="window")
        actor=dict(agent="writer",issue="issue",task=self.run)
        launcher=dict(pid=42,parent=10,session=2,created=80,image="venv",thread=44)
        info=dict(pid=57,parent=42,session=2,created=85,image="python")
        job=job_observer.AttendedJob(identity,11,12,42,None,expected=launcher,
                inspect_process=Mock(return_value=info),read_stage=Mock(),send_permit=Mock())
        def admit():
            return job.admit_worker(identity,actor,57,13,"python")
        with self.assertRaises(ValueError):
            admit()
        job.permitted=True
        kernel.sample.side_effect=lambda j,p:({12:42,13:57}[p],None,2,2)
        for change in (dict(parent=43),dict(session=3),dict(image="other"),dict(pid=58),dict(created=70)):
            with patch.dict(info,change),self.assertRaises(ValueError):
                admit()
        with patch.dict(actor,task=str(uuid4())),self.assertRaises(ValueError):
            admit()
        self.assertEqual(admit()["pid"],57)
        with self.assertRaises(ValueError):
            admit()
        for total,exit_code in ((3,0),(2,1),(2,0)):
            kernel.sample.side_effect=lambda j,p:({12:42,13:57}[p],0 if p==12 else exit_code,0,total)
            if total!=2 or exit_code:
                with self.assertRaises(ValueError):
                    job.terminal()
            else:
                self.assertEqual(job.terminal()["total_processes"],2)
