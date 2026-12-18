from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock
from uuid import uuid4

from decision_loop.checkpoint import Checkpoint
from decision_loop.cross_return import receive, read_route, send_result
from decision_loop.runtime import Runtime
from decision_loop.receipt import ReceiptContext, NativeReceiptError


def uid():
    return str(uuid4())


class Return(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))/"ledger.db"
        self.ws, self.issue, self.project = uid(), uid(), uid()
        self.route = r = dict(dispatch=uid(),request=uid(),lead=uid(),specialist=uid(),
                              requester=uid(),requester_type="member",execution=uid(),
                              scope="native_"+uuid4().hex,action="cover.claim",candidate="a"*64)
        self.result=dict(status="completed",proof="e"*64,**{k:r[k] for k in ("action","scope","execution","candidate")})
        self.project_row=dict(id=self.project,workspace_id=self.ws,lead_type="agent",lead_id=r["lead"])
        self.runs=[dict(id=uid(),agent_id=r["lead"],trigger_comment_id=r["request"])]
        self.rows=[dict(id=r["request"],author_type="member",author_id=r["requester"],issue_id=self.issue,
                        revision=1,type="comment",parent_id=None,content="request"),
                   dict(id=r["dispatch"],author_type="agent",author_id=r["lead"],issue_id=self.issue,
                        revision=1,type="comment",parent_id=r["request"],source_task_id=self.runs[0]["id"],
                        content="delegated")]
        self.active = []
        self.specialist=self.runtime(r["specialist"],r["dispatch"])

    def runtime(self,agent,parent):
        ctx=ReceiptContext(self.ws,self.issue,agent,uid(),parent)
        self.runs.append(dict(id=ctx.run_id,agent_id=agent,trigger_comment_id=parent))
        cp=Checkpoint(self.path,workspace_id=self.ws,project_id=self.project,issue_id=self.issue,
                      checkpoint_id="cross",caller_scope="multica-agent-"+agent)
        api=Mock()
        api.bind.return_value=ctx
        api._json.side_effect=lambda cmd,*args,**kw:self.project_row if cmd=="project" else self.active
        api.runs.side_effect=lambda _:list(self.runs)
        api.comments.side_effect=lambda _:list(self.rows)
        def post(c, key, body, steer_run_id=None):
            row=dict(id=uid(),author_id=c.agent_id,author_type="agent",issue_id=c.issue_id,source_task_id=c.run_id,
                     parent_id=c.parent_id,content=body,type="comment",revision=1)
            if steer_run_id:
                row["supplements"]=[dict(task_id=steer_run_id,status="delivered",delivered_at="2026-12-18T00:00:00Z")]
            self.rows.append(row)
            raise NativeReceiptError("lost response")
        api.add_comment.side_effect=post
        return Runtime(cp,api,ctx,{},None,None)

    def test_review_and_cross_shift(self):
        event=send_result(self.specialist,self.route,self.result)
        rid=event["result_id"]
        self.assertEqual(send_result(self.specialist,self.route,self.result),event)
        lead=self.runtime(self.route["lead"],rid)
        self.assertEqual(read_route(lead,rid),self.route)
        self.assertEqual(receive(lead,self.route,rid)["status"],"awaiting_review")
        lead.native.add_comment.assert_not_called()
        verdict=dict(result_id=rid,execution=self.route["execution"],scope=self.route["scope"],
                     conclusion="已核对领用",missing="待交件",next="原号跟进")
        for change in [dict(next="mention://agent/"+uid()),dict(result_id=uid()),dict(scope=uid())]:
            with self.assertRaises(ValueError):
                receive(lead,self.route,rid,review=verdict|change)
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda _:receive(lead,self.route,rid,review=verdict),range(5)))
        fresh=self.runtime(self.route["lead"],rid)
        self.assertEqual(receive(fresh,self.route,rid)["status"],"returned")
        self.assertEqual(len(self.rows),5)
        self.assertIn("mention://member/"+self.route["requester"],self.rows[-1]["content"])
        self.rows[3]["revision"]=2
        with self.assertRaises(ValueError):
            receive(fresh,self.route,rid)

    def test_existing_run(self):
        lead=self.runtime(self.route["lead"],self.route["request"])
        self.active=[dict(self.runs[-1],status="running",can_supplement=True)]
        rid=send_result(self.specialist,self.route,self.result)["result_id"]
        self.assertEqual(read_route(lead,rid),self.route)
        self.rows[-1]["supplements"][0]["status"]="queued"
        with self.assertRaises(NativeReceiptError):
            receive(lead,self.route,rid)

    def test_lost_unknown_and_reassignment(self):
        api=self.specialist.native
        api.add_comment.side_effect=NativeReceiptError("timeout")
        for _ in range(2):
            self.assertEqual(send_result(self.specialist,self.route,self.result)["status"],"pending")
        self.assertEqual(api.add_comment.call_count,1)
        self.project_row["lead_id"]=uid()
        with self.assertRaises(NativeReceiptError):
            send_result(self.specialist,self.route,self.result)

    def test_invalid_result(self):
        for status in ["committed","unknown","writer_returned"]:
            with self.assertRaises(NativeReceiptError):
                send_result(self.specialist,self.route,dict(self.result,status=status))
        for key in ["request","specialist","dispatch","requester"]:
            with self.assertRaises(ValueError):
                send_result(self.specialist,self.route|{key:uid()},self.result)
        self.specialist.native.add_comment.assert_not_called()
