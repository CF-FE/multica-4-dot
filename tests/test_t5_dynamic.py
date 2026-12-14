"""One policy, real routing readers and transport guard, isolated original services."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from decision_service.t5_policy import effective
from multica_backend.t5_routing import T5Routing
from t5_handoff.enrollment import Registry, activate, save
from t5_handoff.observe import Unverified
from t5_handoff.routing import read_binding
from t5_handoff.sweep import sweep
import test_t5_standard_cutover as fixtures
from test_t5_transport import transport


class Dynamic(unittest.TestCase):
    def setUp(self):
        fixture = fixtures.StandardCutover()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.c, self.p = c, p = fixture.c, fixture.p
        self.native = dict(workspace_id=p.workspace, write_enabled=True, approver_ids=p.policy["approvers"],
                           web_origin="https://example.org", workspace_slug="space",
                           t5_relay=dict(instance_id="tencent",enabled=True))
        self.config = dict(approval_projects={p.project:self.native},github_oauth=dict(confidential_clients={
            "test":dict(caller_scope="g8-private-approval",enabled=True,
                        project_grants={p.project:["approval_read","approval_attest"]})}))
        self.reg = Registry(c.root,c.directory,lambda:self.config,effective)
        cutover = {key: p.policy[key] for key in ("workspace_id", "instance_id", "mode", "cutover_ref", "standard")}
        self.state = dict(schema_version=3, projects={p.project: dict(generation=1, **cutover)},
                          history={}, pilots={}, workspaces={}, delegations={})
        save(self.reg.path,self.state)
        self.receipt = dict(project_id="*",workspace_id=p.workspace, instance_id="tencent",ref="stop-2",
                            stopped_at="2026-01-01T00:00:00Z",work_stopped=True,rest_stopped=True,
                            cleared=True,action="business.approval-relay",endpoint="accepted",recipient="cloud-dot")

    def test_discovery_is_not_backdated_and_revocation_survives_restart(self):
        p,c = self.p,self.c
        self.native.pop("t5_relay")
        self.native["t5_project_class"]="formal"
        self.config["t5_relay_workspaces"]={p.workspace:dict(enabled=True,instance_id="tencent")}
        self.state["projects"].clear()
        self.state["workspaces"][p.workspace]=self.receipt
        save(self.reg.path,self.state)
        self.reg.refresh(1,False)
        self.assertIsNone(self.reg.get(p.project))
        self.reg.refresh(2,True)
        first=self.reg.get(p.project)
        self.assertEqual(first["standard"]["after_cursor"],2)
        restarted=Registry(c.root,c.directory,lambda:self.config,effective)
        restarted.refresh(10,True)
        self.assertEqual(first,restarted.get(p.project))
        self.native["write_enabled"]=False
        restarted.refresh(11,True)
        self.native["write_enabled"]=True
        restarted.refresh(12,True)
        with self.assertRaises(Unverified):
            restarted.get(p.project)
        state=restarted.state()
        self.assertEqual(state["projects"][p.project]["mode"],"revoked")
        with self.assertRaises(Unverified):
            activate(state,p.project,effective(self.config,p.project),self.receipt,12,datetime.now(timezone.utc))

    def test_dynamic_original_transport_and_both_gates(self):
        c,p=self.c,self.p
        with patch.object(sys,"path",[str(Path(__file__).resolve().parents[2]/"task-mailbox-mcp"),*sys.path]):
            from t5_routing import parse_binding, binding_receipt, check_report_grant
        class Lane:
            failed=False
            def __init__(self,*args): pass
            def close(self): pass
            def identity(self,*args): return {"t5_routing":True,"t5_writer":True}
            def call(self,service,tool,args,job=None):
                if tool=="list_events": return c.mail("events",args["cursor"])
                owner=c.jobs[job]
                b=read_binding(c.directory,job)
                if tool=="get_job" and not b: return owner.job(job)
                if tool in ("get_t5_binding","reply_issue_thread","publish_result"):
                    parsed=parse_binding(json.dumps(b),job)
                    with T5Routing(c.directory,dynamic_authority=True).read(SimpleNamespace(route=None,request_id=None)) as (rows,load):
                        assert rows[0].receipt()==binding_receipt(parsed)
                        grant=load(rows[0])
                        assert grant and grant.active()
                        if tool=="reply_issue_thread":
                            assert rows[0].matches(args) and grant.matches_origin(args["content"],p.comments[0])
                        if tool=="publish_result":
                            check_report_grant(json.loads((c.directory/"authority.json").read_bytes()),parsed)
                return c.connect(owner,job,owner.policy)(service,tool,args)
        def run(now):
            with patch("multica_backend.t5_routing._OWNER_UID",os.getuid()), patch.object(transport,"_Lane",Lane), \
                    patch.object(transport,"_Broker",Lane), transport.Transport(p,self.reg) as inbox:
                return sweep(c.root,self.reg,c.projects.__getitem__,inbox,inbox.for_job,c.directory,
                             now=now,trace=c.traces.append)
        self.assertEqual(run(10)["stages"].get("delivered"),1,c.traces)
        c.sign(p)
        p.comments[-1]["content"]=p.sent["content"].splitlines()[-1].replace("请填写实际下一步","沿原项目接续")
        prior=p.record["lead_id"]
        p.record["lead_id"]=c.b.record["lead_id"]
        run(311)
        self.assertFalse(p.mailbox_reports)
        p.record["lead_id"]=prior
        self.assertEqual(run(612)["stages"].get("matched"),1,c.traces)
        self.assertEqual(run(90000)["stages"].get("matched"),1,c.traces)
        self.assertEqual((len(p.native_requests),len(p.mailbox_reports)),(1,1))

    def test_rollback_cannot_reactivate_a_revoked_generation(self):
        reg,p=self.reg,self.p
        reg.refresh(2,True)
        original=reg.get(p.project)
        old_projection=(reg.routing/"authority.json").read_bytes()
        self.native["write_enabled"]=False
        with self.assertRaises(Unverified):
            reg.get(p.project)
        reg.refresh(3,True)
        self.assertEqual(reg.state()["projects"][p.project]["mode"],"revoked")
        # Restore the old reader and its old allow snapshot, never the checkpoint.
        (reg.routing/"authority.json").write_bytes(old_projection)
        restarted=Registry(self.c.root,self.c.directory,lambda:self.config,effective)
        with self.assertRaises(Unverified):
            restarted.get(p.project)
        self.native["write_enabled"]=True
        restarted.refresh(4,True)
        with self.assertRaises(Unverified):
            restarted.get(p.project)
        state=restarted.state()
        old=state["projects"][p.project]
        self.assertEqual(old["standard"],original["standard"])
        old["mode"]="returned"  # isolated completed handback
        receipt=dict(self.receipt,project_id=p.project)
        entry=activate(state,p.project,effective(self.config,p.project),receipt,5,
                       datetime(2026,12,9,4,tzinfo=timezone.utc))
        self.assertEqual(entry["generation"],2)
        self.assertEqual(state["history"][p.project],[old])
        save(reg.path,state)
        restarted.refresh(6,True)
        self.assertEqual(restarted.get(p.project)["standard"]["after_cursor"],5)
        sweep(self.c.root,restarted,self.c.projects.__getitem__,self.c,self.c.connect,self.c.directory,now=10)
        self.assertFalse(p.native_requests)

    def test_same_lead_timeout_in_other_project_does_not_block_relay(self):
        c,p=self.c,self.p
        c.b.target["target_id"]=p.record["lead_id"]
        c.b.record.update(lead_id=p.record["lead_id"],opened_by=p.record["opened_by"])
        c.b.policy["mode"]="managed"
        def fail(_):
            raise TimeoutError
        c.b.approval=fail
        summary=c.run(10)
        self.assertEqual(summary["stages"],{"review":1,"delivered":1})
        self.assertEqual(summary["exceptions"][0]["project_id"],c.b.project)
        self.assertEqual((len(p.native_requests),len(c.b.native_requests)),(1,0))
        c.run(311)
        self.assertEqual(len(p.native_requests),1)

    def test_personal_continuation_and_separate_ordinary_handoff(self):
        from t5_handoff.projects import acceptance
        from unittest.mock import patch
        with patch.object(sys,"path",[str(Path(__file__).resolve().parents[1]/"mcp/tests"),*sys.path]):
            from test_audit_thread import (ROOT, ROOT_PATH, WRITE, NOTE_PATH, COMMENT, ACCEPTED,
                                           AGENT, READ, fixture, row, writes)
        c,p=self.c,self.p
        c.run(10)
        c.sign(p)
        line=p.sent["content"].splitlines()[-1].replace("请填写实际下一步","本人核对在途材料")
        p.comments[-1]["content"]=line
        self.assertEqual(acceptance(line)["next_step"],"本人核对在途材料")
        self.assertEqual(c.run(311)["stages"]["matched"],1)
        c.run(90000)
        self.assertEqual(len(p.native_requests),1)
        # A separate, authorized operator exercises the ordinary native reply.
        thread=[row(ROOT,None)]
        def commit(body):
            self.assertIn("mention://agent/"+AGENT,body["content"])
            self.assertFalse(body["content"].startswith("/note"))
            saved=row(COMMENT,ROOT,content=body["content"])
            thread.append(saved)
            return saved
        with fixture({("GET",ROOT_PATH):thread,("POST",NOTE_PATH):commit}) as (adapter,calls,_):
            api=adapter()
            original=api.call("dot","reply_issue_thread",WRITE)
            self.assertEqual(original["status"],"confirmed")
            self.assertEqual(api.call("dot","reply_issue_thread",WRITE),original)
            thread.append(row(ACCEPTED,COMMENT,author_type="agent",author_id=AGENT,content="已收到，沿原件办理"))
            actual=api.call("dot","read_issue_thread",READ)["comments"]
            self.assertEqual([(x["author_id"],x["parent_id"]) for x in actual if x["id"]==ACCEPTED],[(AGENT,COMMENT)])
            self.assertEqual(len(writes(calls)),1)

    def test_restart_after_original_post_and_lost_report_ack(self):
        # Persist the isolated native service's reply before the sweep can record a delivery.
        import subprocess
        import sqlite3
        c,p=self.c,self.p
        code="""
import os,sys,json
from pathlib import Path
from test_t5_dynamic import Dynamic
from t5_handoff.sweep import sweep
case=Dynamic()
case.setUp()
c,p=case.c,case.p
c.root=Path(sys.argv[1])
c.directory=c.root/'routing'
p.directory=c.directory
case.reg.routing=c.directory
case.reg.path=c.root/'cutovers.json'
def connect(source,key,policy):
    call=c.connect(source,key,policy)
    def send(service,tool,args):
        reply=call(service,tool,args)
        if tool=='reply_issue_thread':
            (c.root/'external.json').write_text(json.dumps([p.sent,p.comments,p.native_requests]))
            os._exit(73)
        return reply
    return send
sweep(c.root,case.reg,c.projects.__getitem__,c,connect,c.directory,now=10)
"""
        env=dict(os.environ,PYTHONPATH=os.pathsep.join(sys.path))
        child=subprocess.run([sys.executable,"-B","-c",code,str(c.root)],env=env,timeout=15)
        self.assertEqual(child.returncode,73)
        with sqlite3.connect(c.root/"state.db") as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],2)
        p.sent,p.comments,p.native_requests=json.loads((c.root/"external.json").read_text())
        c.sign(p)
        p.comments[-1]["content"]=p.sent["content"].splitlines()[-1].replace("请填写实际下一步","沿原号核对")
        p.lose_mail_ack=True
        for now in (311,612,90000):
            report=sweep(c.root,self.reg,c.projects.__getitem__,c,c.connect,c.directory,now=now)
            self.assertEqual(report["events"],0)
        self.assertEqual(report["stages"].get("matched"),1)
        self.assertEqual((len(p.native_requests),len(p.mailbox_reports),len(p.results)),(1,1,1))
        self.assertEqual(report["latest"]["version"],1)
