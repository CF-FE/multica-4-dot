"""Only synthetic native rows. The relay has no live credential or scheduler."""
from datetime import timedelta
import os
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

import first_bridge as bridge
import first_cast as fc
import first_quota as q
import first_window as window
import role_window as w
import test_first_window as fixture
from test_role_window import uid


def terminal(coords,result):
    identity=dict(owner_id=coords["owner_id"],resource=w.RESOURCE,
                  **{k:coords[k] for k in (*w.COORDS,"window_id")})
    outcome=dict(identity=identity,supervisor_final=True,pending=False,processes_after=0)
    if result["status"]=="complete":
        spent=dict(task=coords["run_id"],registration_id=coords["registration_id"],
                   status="writer_returned",used=True)
        outcome.update(job_started=True,debit_confirmed=True,generation_calls=1,
                       exit=0,pid=result["job"]["pid"],wav_sha256=result["wav_sha256"],
                       terminal_sha256=result["terminal_sha256"],
                       guard=[dict(spent,execution=uid(73),action="recording.claim"),
                              dict(spent,execution=uid(74),action="recording.produce")])
    else:
        outcome.update(job_started=False,claim_consumed=False,generation_calls=0,
                       debit_confirmed=False,guard_clear=True,tickets_pending=False)
    return outcome


def relay_fixture(req,coords,now,proof):
    """Used in both the host-local and the isolated two-host test."""
    card=dict(id=w.FIRST_ISSUE,assignee_id=coords["owner_id"],assignee_type="agent",
              workspace_id=coords["workspace_id"],project_id=coords["project_id"],status="in_progress")
    current=dict(issue_id=card["id"],agent_id=card["assignee_id"],kind="direct",runtime_id=uid(8),
                 id=coords["run_id"],workspace_id=coords["workspace_id"],status="running")
    def read(*args):
        return card if args[1]=="get" else [current]
    def post(schedule,parent,content,key):
        if (schedule,parent,content,key)!=(w.SCHEDULE,req["parent"],req["content"],req["operation"]):
            raise AssertionError("changed operation")
        return uid(100 if req["kind"]=="grant" else 101)
    return bridge.relay(req,coords,runtime=uid(8),read=read,post=post,authorize=lambda *a:True,
                        confirm=bridge.supervisor(lambda identity:proof),clock=lambda:now)


class Admission(TestCase):
    def test_after_expiry_operator_history_has_no_new_use(self):
        import first_guard as fg
        spec=dict(issue_id=w.FIRST_ISSUE,workspace_id=uid(7),project_id=uid(8),writer=uid(9),
                  valid_until="2020-01-01T00:00:00Z")
        with patch.dict(os.environ,clear=True),patch.object(fg.os,"name","posix"), \
                patch.object(fg,"_query",return_value=[]) as query:
            self.assertEqual(fg.recording_history(spec,uid(21))["status"],"unconfirmed")
            self.assertIn("BEGIN READ ONLY",query.call_args.args[0])
            query.return_value=[dict(execution=uid(21),committed=True,used="spent",issued="issued",
                                     task=uid(8),reported=False)]
            outcome=fg.recording_history(spec,uid(21))
            self.assertEqual(outcome["status"],"spent_pending_report")
            self.assertFalse(outcome["retry_permitted"] or outcome["execution_permitted"])
            with patch.dict(os.environ,MULTICA_TASK_ID=uid(44)),self.assertRaises(ValueError):
                fg.recording_history(spec,uid(21))

    def test_never_create_ledger_or_revert_to_old_root(self):
        from test_first_quota import LIMITS
        with TemporaryDirectory() as tmp:
            base=Path(tmp).resolve()
            b=dict(issue_id=w.FIRST_ISSUE,workspace_id=uid(1),project_id=uid(2),slot_id="T001_000_042",
                   grant_id=uid(3),registration_id=uid(4),episode="12-01",text_sha256="a"*64,freeze_sha256="b"*64)
            for fn in (q.preview,q.reserve):
                with self.assertRaisesRegex(ValueError,"transferred"):
                    fn(base,b,q.PRODUCE,180,LIMITS,existing=True)
            self.assertEqual(list(base.iterdir()),[])
            for history in (False,True):
                with self.assertRaisesRegex(ValueError,"independently approved"):
                    fc.work_root(b,history=history)
        with self.assertRaisesRegex(ValueError,"scheduling connection"):
            fc.shared_window(None,b)

    def test_supervisor_needs_independent_original(self):
        coords=dict(window_id=uid(10),issue_id=w.FIRST_ISSUE,run_id=uid(14),slot_id="T001_000_032",
                    registration_id=uid(15),owner_id=uid(16))
        result=dict(status="complete",job=dict(pid=44),terminal_sha256="e"*64,wav_sha256="c"*64)
        doc=dict(coords,job_exit=0,job_pid=44,terminal_sha256=result["terminal_sha256"],
                 wav_sha256=result["wav_sha256"],result="complete")
        proof=terminal(coords,result)
        verify=bridge.supervisor(lambda identity:proof)
        self.assertTrue(verify(coords["owner_id"],doc))
        for change in (dict(pending=True),dict(processes_after=1),dict(pid=77),dict(generation_calls=2),
                       dict(terminal_sha256="a"*64),dict(supervisor_final=False)):
            with patch.dict(proof,change),self.assertRaises(ValueError):
                verify(coords["owner_id"],doc)
        with patch.dict(proof["guard"][1],task=uid(50)),self.assertRaises(ValueError):
            verify(coords["owner_id"],doc)
        proof=terminal(coords,dict(status="unclaimed"))
        doc.update(result="unclaimed",supervisor_sha256=bridge.digest(bridge.canonical(proof)))
        self.assertTrue(verify(coords["owner_id"],doc))
        with patch.dict(proof,job_started=True),self.assertRaises(ValueError):
            verify(coords["owner_id"],doc)


@skipUnless(os.name=="posix","single scheduler")
class Loop(TestCase):
    def setUp(self):
        self.f=fixture.Handoff()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.proof=None
        self.coords=self.f.coords
        self.valid=bridge.supervisor(lambda identity:self.proof)
        self.f.valid=self.valid
        self.f.relay.side_effect=self.send

    def send(self,req):
        ack=relay_fixture(req,self.coords,w.now(),self.proof)
        self.assertEqual(ack,self.f.native.post(req["schedule"],req["parent"],req["content"],req["operation"]))
        return ack

    def test_readback_rejects_wrong_input_and_incomplete_history(self):
        grant=self.f.send()
        self.coords=dict(self.coords,window_id=grant["window_id"])
        original=self.f.native.rows[-1]["content"]
        provider=SimpleNamespace(terminal=lambda _:self.proof,accounting=lambda _:None,
                                 current=lambda c,op:bridge.digest(original.encode()))
        def index(_):
            raw=sorted(f'{c["id"]}:{c["parent_id"] or ""}:{c["revision"]}:{bridge.digest(c["content"].encode())}'
                       for c in self.f.native.rows)
            return dict(visible_sha256=bridge.digest(",".join(raw).encode()),total=len(raw),progress=0,unsafe=0)
        provider.index=index
        with patch.object(bridge,"SCHEDULER",provider):
            actual=fc.shared_window(self.f.read,self.coords)
            self.assertEqual(actual["id"],grant["window_id"])
            for change in (dict(grant_id=uid(88)),dict(binding_sha256="c"*64),dict(freeze_sha256="9"*64)):
                with self.assertRaises(ValueError):
                    fc.shared_window(self.f.read,dict(self.coords,**change))
            with patch.object(provider,"index",lambda c:dict(index(c),total=55)),self.assertRaises(ValueError):
                fc.shared_window(self.f.read,self.coords)
            with patch.object(provider,"current",lambda c,op:True),self.assertRaises(ValueError):
                fc.shared_window(self.f.read,self.coords)
            extended=w.payload(original)
            extended["ends_at"]=w.iso(w.instant(extended["ends_at"])+timedelta(minutes=1))
            changed=w.note("单槽预约",extended)
            with patch.dict(self.f.native.rows[-1],content=changed), \
                    patch.object(provider,"current",lambda c,op:bridge.digest(changed.encode())), \
                    self.assertRaises(ValueError):
                fc.shared_window(self.f.read,self.coords)
            result=self.f.finish(grant)
            self.proof=terminal(self.coords,result)
            self.assertEqual(self.f.send(result)["status"],"returned")
            proof={k:v for k,v in self.proof.items() if k not in ("pending","guard","debit_confirmed")}
            provider.terminal=lambda _:dict(proof=proof,pending=False,branch="start",
                                             sha256=bridge.digest(bridge.canonical(proof)))
            provider.accounting=lambda key:dict(identity=key,pending=False,tickets_pending=False,debited=True,
                    operations=[dict(action=r["action"],execution=r["execution"],receipt=r) for r in self.proof["guard"]])
            with self.assertRaises(ValueError):
                fc.shared_window(self.f.read,self.coords)

    def test_late_grant_and_wrong_operation(self):
        self.f.send()
        request=self.f.relay.call_args.args[0]
        with self.assertRaises(ValueError):
            relay_fixture(request,self.coords,w.now()+timedelta(minutes=1),None)
        with self.assertRaises(ValueError):
            relay_fixture(dict(request,operation=uid(80)),self.coords,w.now(),None)

    def test_operator_current_requires_fresh_freeze_and_original_window(self):
        import first_guard
        spec=dict(issue_id=w.FIRST_ISSUE,writer_runtime=uid(8),workspace_id=self.coords["workspace_id"],
                  writer=self.coords["owner_id"])
        grant=self.f.send()
        bound=dict(self.coords,window_id=grant["window_id"])
        card=dict(assignee_id=spec["writer"],assignee_type="agent",status="in_progress",blocked_count=0)
        visible=sorted(f'{c["id"]}:{c["parent_id"] or ""}:{c["revision"]}:{bridge.digest(c["content"].encode())}'
                       for c in self.f.native.rows)
        actual=dict(visible_sha256=bridge.digest(",".join(visible).encode()),total=len(visible),progress=0,unsafe=0)
        with patch.object(fc,"current_project",return_value=card),patch.object(fc,"attest"), \
                patch.object(fc,"dispatch_fields",return_value=bound), \
                patch.object(first_guard,"schedule_index",return_value=actual),patch.object(first_guard,"confirm") as check:
            def current():
                return window.current(self.f.read,spec,bound,grant["grant"],supervisor=self.valid,authorize=self.f.allow)
            self.assertEqual(current(),bridge.digest(self.f.native.rows[-1]["content"].encode()))
            with w.claim_lock(), self.assertRaises(BlockingIOError):
                current()
            check.side_effect=ValueError("new freeze stop")
            with self.assertRaisesRegex(ValueError,"freeze stop"):
                current()
            self.assertEqual(check.call_count,2)

    def test_no_credential_return_and_resume_same_slot(self):
        import first_pair, test_first_pair
        from uuid import uuid5,NAMESPACE_URL
        pair=test_first_pair.ReadPair()
        pair.setUp()
        item=pair.item
        pair.actor["issue"]=item.spec["issue_id"]=item.binding["issue_id"]=w.FIRST_ISSUE
        for rule in pair.rules.values():
            rule["issue"]=w.FIRST_ISSUE
        pair.prepare_ticket()
        b=item.binding
        self.coords.update(owner_id=item.spec["writer"],run_id=item.execution["run_id"],
                           slot_id=item.slot,registration_id=b["registration_id"],
                           project_id=b["project_id"],workspace_id=b["workspace_id"],
                           binding_sha256=fc.slot_pin(b),grant_id=b["grant_id"],freeze_sha256=b["freeze_sha256"])
        ticket=item.live.return_value
        def bind():
            opened=self.f.send()
            ticket["window"]["id"]=ticket["window_id"]=item.execution["window_id"]=opened["window_id"]
            return dict(self.coords,window_id=opened["window_id"])
        def operations():
            return tuple(str(uuid5(NAMESPACE_URL,"guard.operation/v1/"+bridge.digest(bridge.canonical(
                [b["project_id"],op,subject])))) for op,subject in
                (("recording.claim",first_pair.claim_only(b)),
                 ("recording.produce",pair.generate)))
        self.f.relay.side_effect=lambda req:self.f.native.post(req["schedule"],req["parent"],
                                                              req["content"],req["operation"])
        first=bind()
        ids=operations()
        resolve=pair.g.resolve.side_effect
        with patch.object(pair.g,"resolve",side_effect=lambda op:resolve(op) if op=="recording.claim"
                          else (pair.actor,"fixture",[])),self.assertRaisesRegex(ValueError,"check_original_question"):
            first_pair.require_pair(item,pair.g)
        self.assertFalse(any(call.args[1]["mode"] in ("prepare","consume") for call in pair.g.request.call_args_list))
        result=dict(first,status="unclaimed",generation_calls=0,job_started=False,claim_consumed=False,pending=False)
        self.proof=terminal(first,result)
        with patch.dict(self.proof,tickets_pending=True),self.assertRaises(ValueError):
            self.f.send(dict(result,supervisor_sha256=bridge.digest(bridge.canonical(self.proof))))
        result["supervisor_sha256"]=bridge.digest(bridge.canonical(self.proof))
        self.assertEqual(self.f.send(result)["status"],"returned")
        new=uid(411)
        pair.actor["task"]=self.coords["run_id"]=item.execution["run_id"]=ticket["run_id"]=new
        ticket["window"]["run_id"]=new
        for rule in pair.rules.values():
            rule["task"]=new
        second=bind()
        self.assertNotEqual(first["window_id"],second["window_id"])
        self.assertEqual(first["registration_id"],second["registration_id"])
        self.assertEqual(operations(),ids)
        self.assertIsNone(first_pair.require_pair(item,pair.g))
