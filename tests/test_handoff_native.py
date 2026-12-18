import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4
from decision_loop.checkpoint import Checkpoint
from decision_loop.handoff import handoff, recover
from decision_loop.receipt import ReceiptContext, NativeReceiptError
from decision_loop.runtime import Runtime


def uid():
    return str(uuid4())


class HandoffTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        ctx = ReceiptContext(uid(),uid(),uid(),uid(),uid())
        cp = Checkpoint(Path(root)/"checkpoint.db",workspace_id=ctx.workspace_id,project_id=uid(),
                        issue_id=ctx.issue_id,checkpoint_id="work",caller_scope="multica-agent-"+ctx.agent_id)
        api = self.api = Mock()
        api.bind.return_value = ctx
        self.rt = Runtime(cp,api,ctx,{},None,None)
        self.rows = [dict(id=ctx.parent_id, issue_id=ctx.issue_id,revision=1)]
        self.runs = [dict(id=ctx.run_id, agent_id=ctx.agent_id,trigger_comment_id=ctx.parent_id)]
        api.comments.side_effect = lambda _: list(self.rows)
        api.runs.side_effect = lambda _: list(self.runs)
        def post(actor,key,body):
            self.rows.append(dict(id=uid(),issue_id=actor.issue_id,parent_id=actor.parent_id,
                author_id=actor.agent_id,author_type="agent",source_task_id=actor.run_id,content=body,
                created_at="2026-12-17T05:01:05Z",revision=1,type="comment"))
            raise NativeReceiptError("lost response")
        api.add_comment.side_effect=post
        self.data=dict(action="qualification.register",scope="native_"+uuid4().hex,execution=uid(),
                       proof="e"*64,candidate="a"*64,status="registered")

    def test_lost_reply_reload_and_concurrent_return(self):
        event=handoff(self.rt,self.data)
        self.assertEqual(event["status"],"awaiting_review")
        key=event["execution"]
        self.assertEqual(recover(self.rt,key),event)
        self.assertEqual(self.api.add_comment.call_count,1)
        ctx=replace(self.rt.context,run_id=uid())
        self.api.bind.return_value=ctx
        rt=replace(self.rt,context=ctx)
        self.runs.append(dict(id=ctx.run_id,agent_id=ctx.agent_id,trigger_comment_id=ctx.parent_id))
        review=dict(execution=key,result_id=event["result_id"],scope=self.data["scope"],
                    conclusion="本次仅登记",missing="无",next="交还原请求方")
        with self.assertRaises(ValueError):
            recover(rt,key,review=dict(review,result_id=uid()))
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda _:recover(rt,key,review=review),range(4)))
        returned=recover(rt,key)
        self.assertEqual(returned["status"],"returned")
        self.assertEqual(self.api.add_comment.call_count,3)
        self.assertTrue(all("mention://" not in r["content"] for r in self.rows[1:]))
        self.rows[2]["revision"]=2
        with self.assertRaises(NativeReceiptError):
            recover(rt,key)

    def test_resume_below_result_not_foreign_trigger(self):
        event=handoff(self.rt,self.data)
        review=dict(execution=event["execution"],result_id=event["result_id"],scope=self.data["scope"],
                    conclusion="仅登记",missing="无",next="原线程回程")
        for parent in (uid(),event["result_id"]):
            ctx=replace(self.rt.context,run_id=uid(),parent_id=parent)
            self.api.bind.return_value=ctx
            rt=replace(self.rt,context=ctx)
            self.runs.append(dict(id=ctx.run_id,agent_id=ctx.agent_id,trigger_comment_id=parent))
            if parent != event["result_id"]:
                with self.assertRaises(NativeReceiptError):
                    recover(rt,event["execution"],review=review)
            else:
                self.assertEqual(recover(rt,event["execution"],review=review)["status"],"returned")
                self.assertEqual(self.rows[-1]["parent_id"],event["result_id"])

    def test_changed_parent_or_authority(self):
        event=handoff(self.rt,self.data)
        self.api.bind.return_value=replace(self.rt.context,agent_id=uid())
        with self.assertRaises(NativeReceiptError):
            recover(self.rt,event["execution"])
        self.api.bind.return_value=self.rt.context
        self.rows[0]["revision"]=2
        with self.assertRaises(NativeReceiptError):
            recover(self.rt,event["execution"])
        self.assertEqual(self.api.add_comment.call_count,1)

    def test_unknown_and_missing_result(self):
        for status in ("writer_returned","committed","unknown"):
            with self.assertRaises(ValueError):
                handoff(self.rt,dict(self.data,status=status))
        self.api.add_comment.side_effect=NativeReceiptError("lost write")
        self.assertEqual(handoff(self.rt,self.data)["status"],"pending")
        self.assertEqual(handoff(self.rt,self.data)["status"],"pending")
        self.assertEqual(self.api.add_comment.call_count,1)
