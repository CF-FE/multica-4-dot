"""B09-B12: event 101 is the first evidence that an unlisted project exists."""
from copy import deepcopy
from datetime import datetime
import json
import sqlite3
import unittest
from unittest.mock import patch

from t5_handoff.enrollment import Registry, save
from t5_handoff.observe import Unverified, digest
from t5_handoff.routing import read_binding
from t5_handoff.sweep import sweep
from t5_handoff.workspace import record_workspace
import test_t5_standard_cutover as fixtures
from test_t5_transport import transport


class Workspace(unittest.TestCase):
    def setUp(self):
        base=fixtures.StandardCutover()
        base.setUp()
        self.addCleanup(base.doCleanups)
        self.c,self.p=case,p=base.c,base.p
        self.t="2026-12-09T02:00:00+00:00"
        self.rule=dict(instance_id="tencent",enabled=True,delegation_id="delegation-1",
                       eligible_after=self.t,excluded_projects=[])
        self.grant={k:p.policy[k] for k in ("instance_id","workspace_id","recipient","approvers","issue_base_url")}
        self.grant.update(source="workspace",project_id=p.project,delegation_id="delegation-1",
                          eligible_after="2026-12-09T02:30:00Z",actions={"business.approval-relay":{"endpoint":"accepted"}})
        self.receipt=dict(scope="all-projects-v1",workspace_id=p.workspace,project_id="*",instance_id="tencent",
                          delegation_id="delegation-1",recipient="cloud-dot",action="business.approval-relay",
                          endpoint="accepted",cleared=True,plans={key:dict(id=key,revision="v1",stopped=True,at=self.t)
                                                              for key in ("work","rest")})
        self.state=dict(schema_version=3,projects={},workspaces={},history={},pilots={})
        self.cut=record_workspace(self.state,p.workspace,self.rule,self.receipt,100,datetime.fromisoformat(self.t))
        save(case.root/"cutovers.json",self.state)
        with sqlite3.connect(case.root/"state.db") as db:
            db.execute("pragma user_version=100")
        self.more=False
        self.event=101
        self.checks=[]
        self.before_write=lambda:None

    def run_sweep(self, now):
        case,p,test=self.c,self.p,self
        def discover(config,pid,rule,request):
            self.checks.append((pid,request))
            self.assertEqual((pid,request),(p.project,p.approval_id))
            return deepcopy(self.grant)
        registry=Registry(case.root,case.directory,lambda:dict(approval_projects={}),
                          lambda *_:self.fail("no per-project configuration"),workspace=p.workspace,
                          rule_for=lambda *_:self.rule, discover=discover)
        class Lane:
            failed=False
            def __init__(self,*args): pass
            def close(self): pass
            def identity(self,*args): return {"t5_routing":True,"t5_writer":True}
            def call(self,service,tool,args,job=None):
                if tool=="list_events":
                    cursor=int(args["cursor"])
                    events=[] if cursor>=test.event else [dict(cursor=test.event,job_id=p.key,
                            event_type="JOB_PERSISTED",data=dict(payload_hash=digest(p.payload)))]
                    return dict(events=events,has_more=test.more,next_cursor=max(cursor,test.event))
                bound=read_binding(case.directory,job)
                if tool=="get_job" and not bound: return p.job(job)
                if tool in ("get_t5_binding","reply_issue_thread","publish_result"):
                    grant=json.loads((case.directory/"authority.json").read_bytes())["projects"][p.project]
                    test.assertEqual(grant["active_jobs"],[p.key])
                    if tool=="get_t5_binding" and bound["mode"]=="managed":test.before_write()
                return case.connect(p,job,p.policy)(service,tool,args)
        with patch.object(transport,"_Lane",Lane),patch.object(transport,"_Broker",Lane),transport.Transport(p,registry) as inbox:
            result=sweep(case.root,registry,case.projects.__getitem__,inbox,inbox.for_job,
                         case.directory,now=now,trace=case.traces.append)
        self.assertNotIn(p.project,json.loads((case.directory/"authority.json").read_bytes())["projects"])
        return result

    def test_first_job_101_after_discovery_and_restart(self):
        c,p=self.c,self.p
        first=self.run_sweep(10)
        self.assertEqual((first["cursor"],first["stages"]),(101,{"delivered":1}),c.traces)
        self.assertEqual(len(p.native_requests),1)
        c.sign(p)
        p.comments[-1]["content"]=p.sent["content"].splitlines()[-1].replace("请填写实际下一步","按原号处理")
        p.lose_mail_ack=True
        self.run_sweep(311)
        self.assertEqual(self.run_sweep(612)["stages"],{"matched":1},c.traces)
        n=len(self.checks)
        self.assertEqual(self.run_sweep(613)["events"],0)
        self.assertEqual(len(self.checks),n)
        self.assertEqual((len(p.native_requests),len(p.results),len(p.mailbox_reports)),(1,1,1))
        self.assertEqual(json.loads((c.root/"cutovers.json").read_bytes()),self.state)

    def test_incomplete_page_keeps_checkpoint_and_first_item(self):
        self.more=True
        self.run_sweep(10)
        self.assertFalse(self.p.sent)
        self.more=False
        self.assertEqual(self.run_sweep(311)["stages"],{"delivered":1},self.c.traces)

    def test_later_access_cannot_backdate(self):
        self.grant["eligible_after"]=self.p.comments[0]["created_at"]
        self.assertEqual(self.run_sweep(10)["stages"],{"review":1})
        self.assertFalse(self.p.sent)
        self.assertFalse(read_binding(self.c.directory,self.p.key))

    def test_wrong_receipts_and_immutable_high_water(self):
        for change in (dict(scope="formal"),dict(project_id=self.p.project),dict(plans={}),
                       dict(action="other"),dict(instance_id="other"),dict(cleared=False)):
            with self.assertRaises((KeyError,Unverified)):
                record_workspace({},self.p.workspace,self.rule,dict(self.receipt,**change),100,
                                 datetime.fromisoformat(self.t))
        again=record_workspace(self.state,self.p.workspace,self.rule,self.receipt,101,
                               datetime.fromisoformat("2026-12-09T03:00:00Z"))
        self.assertEqual(again["standard"],{"after_cursor":100,"after_utc":self.t})

    def test_live_revocation_at_claim_with_valid_cache(self):
        self.before_write=lambda:self.rule.update(enabled=False)
        self.assertEqual(self.run_sweep(10)["stages"],{"review":1})
        self.assertFalse(self.p.native_requests)
        self.assertFalse(self.p.mailbox_reports)

    def test_report_only_then_handback_and_next_generation(self):
        from t5_handoff.workspace import narrow, handback
        old=deepcopy(self.rule)
        limited=dict(old,relay_enabled=False,report_enabled=True)
        narrow(self.cut,old,limited)
        self.assertEqual(self.cut["mode"],"drain")
        with self.assertRaises(Unverified):
            narrow(self.cut,limited,old)
        narrow(self.cut,limited,None)
        self.assertEqual(self.cut["mode"],"revoked")
        receipt=dict(self.receipt,generation=1,handover_ref="both-read",backend_confirmed=True,
                     mailbox_confirmed=True)
        with self.assertRaises(Unverified):
            handback(self.state,self.p.workspace,dict(receipt,mailbox_confirmed=False))
        handback(self.state,self.p.workspace,receipt)
        next_rule=dict(old,delegation_id="delegation-2")
        second=record_workspace(self.state,self.p.workspace,next_rule,dict(self.receipt,delegation_id="delegation-2"),
                                105,datetime.fromisoformat("2026-12-09T04:00:00Z"))
        self.assertEqual(second["generation"],2)
        self.assertEqual(self.state["delegation_history"][self.p.workspace][0]["mode"],"returned")
        save(self.c.root/"cutovers.json",self.state)
        self.run_sweep(10)
        self.assertFalse(self.p.native_requests)
