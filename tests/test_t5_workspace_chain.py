"""One new project, real Decision MCP/OAuth and SQLite, isolated native and transport edges."""
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from decision_service.dot_poll import mcp_connection
from decision_service.t5_policy import workspace_rule, effective
from decision_service.t5_workspace import workspace_enrollment
from multica_backend.t5_routing import T5Routing
from t5_handoff.enrollment import Registry, save
from t5_handoff.host import register_standard
from t5_handoff.observe import digest
from t5_handoff.routing import read_binding
from t5_handoff.standard import prepare_card, read_current_origin
from t5_handoff.sweep import sweep
from t5_handoff.workspace import record_workspace
import test_t5_intake_delegation as native
from test_t5_projects import Project
from test_t5_transport import transport


class FirstStandardJob(unittest.TestCase):
    def test_unlisted_project_through_receipt_and_empty_page(self):
        with patch.object(sys,"path",[str(Path(__file__).resolve().parents[2]/"task-mailbox-mcp"),*sys.path]):
            from mailbox_store import Store
            from t5_routing import binding_receipt, matches_job, matches_result, check_report_grant
        root=Path(self.enterContext(TemporaryDirectory()))
        routing=root/"routing"
        (routing/"bindings").mkdir(parents=True)
        (routing/"routing.lock").touch()
        store=Store(root/"mail.sqlite")
        server=native.DelegatedRegistrarMCPTests()
        self.addCleanup(server.doCleanups)
        server.start()
        ws=native.WORKSPACE
        settings=json.loads(server.settings_export.read_text())
        rule=workspace_rule(settings,ws)
        state=dict(schema_version=3,projects={},pilots={},history={},workspaces={})
        receipt=dict(scope="all-projects-v1",project_id="*",workspace_id=ws,instance_id="tencent",
                     delegation_id=rule["delegation_id"],action="business.approval-relay",endpoint="accepted",
                     cleared=True,recipient="cloud-dot",plans={k:dict(id=k,stopped=True,revision="1",at=server.boundary)
                                                             for k in ("rest","work")})
        record_workspace(state,ws,rule,receipt,0,datetime.fromisoformat(server.boundary))
        save(root/"cutovers.json",state)
        pid,issue,parent=server.add_project(6)
        tokens=server.grant_client()
        request=dict(request_key="one",version="r1",subject="样本",business_action="核对签收",boundary="只转达")
        async def mail(tool,args):
            return getattr(store,tool)(**args)
        async def read(**scope):
            return await read_current_origin(**scope,read=server.multica)
        async def register():
            async with mcp_connection(server.origin+"/mcp",native.REGISTRAR_TOKEN,5) as registrar:
                draft=await prepare_card("FIX-6",request,decisions=registrar,read=server.multica)
                server.comments[issue][0]["content"]+="\n"+draft["parent_line"]
                await register_standard(registrar,mail,project=server.projects[pid],issue=server.issues[issue],
                                        thread=dict(instance_id="tencent"),parent_id=parent,read_origin=read)
            async with mcp_connection(server.origin+"/mcp",tokens["access_token"],5) as witness:
                await witness("record_approval_reply",dict(project_id=pid,request_id=draft["request_id"],
                              decision="approved",approver_id=native.APPROVER,reply_ref="test:one"))
            return draft
        draft=asyncio.run(register())
        job,request_id=draft["job_id"],draft["request_id"]
        p=Project(job,pid)
        p.directory,p.workspace,p.root_id=routing,ws,parent
        p.approval_id=request_id
        p.target=store.get_job(job)["payload"]["target"]
        p.approval=lambda key:server.worker_read(pid,key)["approval"]
        p.runs=lambda _:p.history
        registry=Registry(root,routing,lambda:settings,effective,workspace=ws,rule_for=workspace_rule,
                          discover=lambda config,project,rule,key:workspace_enrollment(config,ws,project,request_id=key)[0])
        counters=[]
        class Lane:
            failed=False
            def __init__(self,*args): pass
            def close(self): pass
            def identity(self,*args): return {"t5_routing":True,"t5_writer":True}
            def call(self,service,tool,args,job=None):
                if tool=="list_events":return store.list_events(**args)
                b=read_binding(routing,job)
                if tool=="get_job":
                    row=store.get_job(job)
                    if b:
                        assert matches_job(b,row)
                        row["t5_binding"]=binding_receipt(b)
                    return row
                if tool=="get_result":return store.get_result(**args)
                if tool=="publish_result":
                    check_report_grant(json.loads((routing/"authority.json").read_bytes()),b)
                    assert matches_result(b,args["event_id"],args["result"])
                    counters.append(tool)
                    return store.publish_result(**args,require_latest_event=True)
                with T5Routing(routing,dynamic_authority=True).read(SimpleNamespace(route=None,request_id=None)) as (records,load):
                    grant=load(records[0])
                    assert grant and grant.active()
                    if tool=="get_t5_binding":
                        return dict(t5_binding=records[0].receipt(),unresolved=dict(scope=0,unattributed=0))
                    assert tool=="reply_issue_thread" and records[0].matches(args)
                    assert grant.matches_origin(args["content"],server.comments[issue][0])
                    counters.append(tool)
                    p.sent=args
                    p.claim=True
                    return dict(status="confirmed",receipt=dict(author_id=p.author,parent_id=parent,comment_id=native.uid(1101)))
        def run(now):
            with patch("multica_backend.t5_routing._OWNER_UID",os.getuid()),patch.object(transport,"_Lane",Lane), \
                    patch.object(transport,"_Broker",Lane),transport.Transport(p,registry) as conn:
                return sweep(root,registry,lambda _:p,conn,conn.for_job,routing,now=now,trace=traces.append)
        traces=[]
        self.assertEqual(run(1)["stages"],{"delivered":1},traces)
        stamp=datetime.now(timezone.utc).isoformat()
        cid=native.uid(1101)
        server.comments[issue].append(dict(server.comments[issue][0],id=cid,parent_id=parent,author_type="member",
                                          author_id=p.author,content=p.sent["content"],created_at=stamp,updated_at=stamp))
        p.delivery=lambda _:dict(author_id=p.author,comment_id=cid,handoff_id=p.sent["request_id"],
                                 thread_id=parent,content=p.sent["content"])
        server.comments[issue].append(dict(server.comments[issue][0],id=native.uid(1102),parent_id=cid,
                  content=p.sent["content"].splitlines()[-1].replace("请填写实际下一步","核对原卡"),created_at=stamp,updated_at=stamp))
        p.history=[dict(id=native.uid(1103),agent_id=native.LEAD,project_id=pid,workspace_id=ws,issue_id=issue,
                        started_at=stamp,completed_at=stamp,trigger_comment_id=cid,status="completed")]
        self.assertEqual(run(302)["stages"],{"matched":1},traces)
        self.assertEqual(run(303)["cursor"],2,traces)
        idle=run(304)
        self.assertEqual(idle["events"],0)
        self.assertEqual(counters,["reply_issue_thread","publish_result"])
        result=store.get_result(job)
        self.assertEqual((idle["latest"]["result_hash"],result["version"]),(digest(result["result"]),1))
