"""Use the isolated HTTPS fixture with separate native task tokens, never a live Issue."""
from contextlib import nullcontext
from functools import partial
import json
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import test_native_sources as fixture
from test_native_sources import uid,cli,sql,digest
from decision_loop import cross,cover,reply,audio
from decision_loop.checkpoint import Checkpoint
from decision_loop.receipt import ReceiptContext,NativeReceiptError

ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get("GUARD_SYNTHETIC")=="1","synthetic only")
class Cross(unittest.TestCase):
    review=fixture.Enrollment.review

    def setUp(self):
        fixture.Enrollment.setUp(self)
        self.work=Path(self.enterContext(TemporaryDirectory()))
        self.lead,self.lt,self.key2=uid(),uid(),uid()
        self.lt_token="mat_"+digest(uid())[:40]
        sql(f"""UPDATE project SET lead_id='{self.lead}' WHERE id='{self.proj}';
            INSERT INTO agent VALUES ('{self.lead}','{self.ws}',null,null);
            INSERT INTO agent_task_queue VALUES ('{self.lt}','{self.card}','{self.lead}','running',now()-interval '5 minutes',NULL);
            INSERT INTO task_token(token_hash,task_id,workspace_id,user_id,agent_id,expires_at)
                VALUES ('{digest(self.lt_token)}','{self.lt}','{self.ws}','{self.owner}','{self.lead}',now()+interval '1 hour')""")
        self.env=self.enterContext(patch.dict(os.environ,MULTICA_AGENT_ID=self.agent))
        self.identity=self.enterContext(patch.object(cli.client,"native_identity",return_value=(self.task,self.token)))
        self.classify=partial(cli.reply_client.classify,include_plan=True)
        self.runs=[]
        self.active=[]
        self.posts=[]

    def comment(self,author,body,parent=None,task=None):
        key=uid()
        kind="member" if author==self.owner else "agent"
        sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,parent_id,created_at,updated_at)
              VALUES ('{key}','{self.ws}','{self.card}','{kind}','{author}',$q${body}$q$,
                nullif('{task or ""}','')::uuid,nullif('{parent or ""}','')::uuid,clock_timestamp(),clock_timestamp())""")
        return key

    def pair(self,q,a,parent=None):
        qid=self.comment(self.lead,q,parent,self.lt)
        aid=self.comment(self.owner,a,qid)
        return dict(question_id=qid,answer_id=aid,question_revision=1,answer_revision=1,
                    question_sha=digest(q),answer_sha=digest(a))

    def session(self,agent,task,parent):
        self.env["MULTICA_AGENT_ID"]=agent
        self.identity.return_value=(task,self.lt_token if agent==self.lead else self.token)
        cp=Checkpoint(self.work/(agent+".db"),workspace_id=self.ws,project_id=self.proj,
                      issue_id=self.card,checkpoint_id="continuation",caller_scope="multica-agent-"+agent)
        api=Mock()
        ctx=ReceiptContext(self.ws,self.card,agent,task,parent)
        api.bind.return_value=ctx
        api.comments.side_effect=lambda _:json.loads(sql(f"SELECT json_agg(c) FROM comment c WHERE issue_id='{self.card}'"))
        api.runs.return_value=self.runs
        api._json.side_effect=lambda *args,**kw:self.active if args[0]=="issue" else dict(
            id=self.proj,workspace_id=self.ws,lead_type="agent",lead_id=self.lead)
        def post(ctx,key,body):
            self.posts.append(self.comment(agent,body,parent,task))
            raise NativeReceiptError("lost response")
        api.add_comment.side_effect=post
        self.runs.append(dict(id=task,agent_id=agent,status="running",trigger_comment_id=parent))
        return SimpleNamespace(native=api,context=ctx,checkpoint=cp)

    def grant(self,action,subject):
        execution=cli.client.operation(action,subject,self.proj)
        version=fixture.sha256(cli.client.canonical([execution])).hexdigest()
        payload=dict(self.payload,action=action,subjects=[subject],executions=[execution],candidate=version,max_uses=1)
        q=self.comment(self.agent,fixture.question(payload),task=self.task)
        self.comment(self.owner,"同意",q)
        g=cli.run(["bind","auto","isolated","--action",action,"--subjects",str(self.manifest(subject))])
        review=self.review(g["review_digest"])
        return dict(intent=execution,action=action,scope=g["scope"],candidate=version,purpose="isolated",
                    review=review["id"],review_sha=review["sha"])

    def manifest(self,subject):
        p=self.work/"inputs.json"
        p.write_text(json.dumps([subject]))
        return p

    def flow(self,plan,inputs,start,*,negative=False):
        rt=self.session(self.lead,self.lt,None)
        prior=self.pair("候选 "+plan["candidate"]+" 的验收反馈如何？","完整，清晰")
        event=reply.record_reply(rt.checkpoint,"feedback",prior,self.classify)
        plan.update(specialist=self.agent,prior=event["operation_id"],inputs_sha=reply.inputs_hash(inputs))
        answer=self.pair(reply.plan_question(event,plan),"可以，先核对再处理",prior["answer_id"])
        link=dict(prior_kind="feedback",prior=prior,reply=answer)
        self.runs.clear()
        rt=self.session(self.lead,self.lt,answer["answer_id"])
        def dispatch():
            return reply.continue_verified(rt,link,self.classify,cli,inputs=inputs)
        with self.assertRaises(PermissionError):
            cli.client.resolve(plan["action"])
        self.active.append(dict(agent_id=self.agent,status="running"))
        self.assertEqual(dispatch()["status"],"in_flight")
        self.active.clear()
        out=dispatch()
        self.assertEqual(out["status"],"delegated",out)
        self.assertEqual(dispatch(),out)
        did=out["dispatch"]
        self.assertEqual(self.posts,[did])
        specialist=self.session(self.agent,self.task,did)
        self.runs[-1]["attribution"]=dict(precise=True,source="delegation",delegated_from_task_id=self.lt,
                                         evidence=dict(kind="comment",ref_id=did))
        start(did)
        if negative:
            sql(f"UPDATE project SET lead_id='{self.peer}' WHERE id='{self.proj}'")
            with self.assertRaises((ValueError,PermissionError)):
                cross.perform(specialist,cli.client,self.classify)
            sql(f"UPDATE project SET lead_id='{self.lead}' WHERE id='{self.proj}'")
            self.comment(self.owner,"取消之前的授权",str(__import__('uuid').UUID(plan["scope"][7:])))
            self.assertEqual(cross.perform(specialist,cli.client,self.classify)["status"],"blocked")
            self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{plan['scope']}'"),"0")
            return
        result=cross.perform(specialist,cli.client,self.classify)
        self.assertEqual(result["status"],"awaiting_review",result)
        self.assertEqual(cross.perform(specialist,cli.client,self.classify),result)
        self.assertEqual(len(self.posts),2)
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{plan['scope']}'"),"1")
        rid=result["result_id"]
        # A separate primary Run under the result comment.
        new=uid()
        sql(f"""UPDATE task_token SET task_id='{new}' WHERE task_id='{self.lt}';
           INSERT INTO agent_task_queue VALUES ('{new}','{self.card}','{self.lead}','running',now(),NULL)""")
        lead=self.session(self.lead,new,rid)
        previous=lead.checkpoint
        lead.checkpoint=Checkpoint(self.work/"wrong.db",workspace_id=self.ws,project_id=self.proj,
                                   issue_id=self.card,checkpoint_id="other",caller_scope="multica-agent-"+self.lead)
        with self.assertRaises(NativeReceiptError):
            cross.collect(lead,cli.client,rid)
        lead.checkpoint=previous
        self.assertEqual(cross.collect(lead,cli.client,rid)["status"],"awaiting_review")
        verdict=dict(execution=plan["intent"],scope=plan["scope"],result_id=rid,conclusion="fixture verified",
                     missing="none",next="return")
        final=cross.collect(lead,cli.client,rid,verdict)
        self.assertEqual(final["status"],"returned")
        self.assertEqual(cross.collect(lead,cli.client,rid),final)
        self.assertEqual(len(self.posts),4)
        self.assertIn("mention://member/"+self.owner,sql(f"SELECT content FROM comment WHERE id='{self.posts[-1]}'"))

    def test_cover(self):
        self.layout(False)

    def test_changed_lead_and_revocation(self):
        self.layout(True)

    def layout(self,negative):
        path=ROOT/"deployment/fanren-cover/test_handoff.py"
        with patch.object(sys,"path",[str(path.parent),*sys.path]):
            case=runpy.run_path(str(path))["Handoff"]()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.approve()
        h=case.h
        dispatch=h.attempt()["dispatch"]
        cycle=sys.modules["cycle"]
        subject=cycle.claim_subject(h.slots.get(h.source))
        inputs=dict(source=h.source,dispatch=dispatch,release="b"*64)
        plan=self.grant("cover.claim",subject)
        def start(did):
            h.run=self.task
            h.parent=did
            h.issue=self.card
            h.agent=self.agent
            h.policy=dict(h.policy,lead=self.lead,designer=self.agent,project=self.proj)
            h.thread.comments[did]=dict(id=did,issue_id=self.card,author_type="agent",author_id=self.lead,
                source_task_id=self.lt,type="comment",revision=1,content="verified by outer route")
            # Retain actual SQLite transition. Host-native eligibility has separate fixture tests.
            h.refresh=Mock()
            h.reconcile=Mock(return_value=dict(status="posted",dispatch=dispatch))
            slot=h.slots.get(h.source)
            h.source_check=Mock(return_value=slot["data"]["context"])
            h.permission=Mock(return_value=slot["data"]["proof"])
            h.eligible=Mock()
            h.plans=Mock(return_value=[({"id":slot["data"]["proposal"]},slot["data"]["plan"])])
        with patch.object(cover,"_load",side_effect=lambda *_:nullcontext((h,cycle))):
            self.flow(plan,inputs,start,negative=negative)
        self.assertEqual(h.slots.get(h.source)["state"],"posted" if negative else "claimed")

    def test_produce(self):
        self.voice("recording.produce")

    def test_rework(self):
        self.voice("recording.rework")

    def voice(self,action):
        slot=dict(resource="slot",version="v1",operation_id="reserve")
        take=dict(resource="slot",version="v1",operation_id="take")
        plan=self.grant(action,take)
        claim=self.grant("recording.claim",slot)
        data=dict(issue=self.card,slot="fixture",release="e"*64,dispatch=uid(),window=uid(),
                  owner_run=self.lt,claim_execution=claim["intent"],
                  **{"claim_"+k:claim[k] for k in ("scope","candidate","purpose","review","review_sha")})
        c=Mock(recording_action=action,slot="fixture",claim=self.work)
        c.binding=dict(issue_id=self.card,project_id=self.proj)
        c.profiles=dict(owner=self.lead)
        c.execution=dict(run_id=self.lt,window_id=data["window"],dispatch_id=data["dispatch"])
        c.claim_subject.return_value=slot
        c.observed.return_value=dict(status="complete",run_id=self.lt,
            job=dict(actual_exit_code=0,own_job_active_processes_after=0),
            request_sha256=digest("request"),terminal_sha256=digest("terminal"),wav_sha256=digest("fixture"))
        role,first,entry=Mock(),Mock(),Mock(HERE=self.work)
        role.Cast.return_value=c
        first.binding.return_value=c.binding
        entry.file.return_value=b"{}"
        effects=[]
        def submit(read,*,continuation):
            job=Mock()
            job.subject.return_value=take
            ticket=read()
            continuation.verify_job(c,job)
            def reserve():
                (self.work/"attempt.json").write_text(json.dumps(dict(ticket=ticket)))
                effects.append("reserve")
            continuation.reserve(c,reserve)
            continuation.guard._write(action,take,lambda:effects.append(action))
            raise OSError("lost local response")
        c.submit.side_effect=submit
        with patch.object(audio,"modules",return_value=(entry,first,role)),patch.object(audio,"live",return_value={}):
            self.flow(plan,data,lambda _:None)
        self.assertEqual(effects,["reserve",action])
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{claim['scope']}'"),"1")
