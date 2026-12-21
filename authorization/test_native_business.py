"""Disposable native approval and continuation fixtures, never a live Run."""
from base64 import b64encode
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import test_native_sources as fixture
from test_native_sources import cli, sql, uid


@unittest.skipUnless(os.getenv("GUARD_SYNTHETIC") == "1", "synthetic database only")
class Business(unittest.TestCase):
    call = fixture.Enrollment.call
    review = fixture.Enrollment.review

    def setUp(self):
        fixture.Enrollment.setUp(self)
        for mock in (patch.dict(os.environ, MULTICA_AGENT_ID=self.agent),
                     patch.object(cli.client, "native_identity", return_value=(self.task, self.token)),
                     patch.object(cli.client, "request", side_effect=self.transport)):
            mock.start()
            self.addCleanup(mock.stop)

    def transport(self, token, request):
        self.assertEqual(token, self.token)
        return self.call(request)

    def test_sample_adoption(self):
        subject = dict(resource="sample-B", version="v1", operation_id="intent")
        action = "sample.adopt"
        execution = cli.client.operation(action, subject, self.proj)
        nonce = fixture.digest(uid())
        challenges = []
        effects = []

        def process(cmd, **kw):
            if cmd[0] != "/usr/bin/openssl":
                return fixture.reader(cmd, **kw)
            self.assertEqual(cmd[1:4], ["dgst", "-sha256", "-sign"])
            self.assertEqual(kw["input"], f"guard.dispatch/v1\n{nonce}\n{self.task}\n{execution}".encode())
            challenges.append(execution)
            return subprocess.CompletedProcess(cmd, 0, stdout=b"fixture-signature")

        def effect(signature, task):
            self.assertEqual(signature, b64encode(b"fixture-signature").decode())
            self.assertEqual(task, self.task)
            effects.append(execution)

        with TemporaryDirectory() as folder, patch.object(subprocess, "run", side_effect=process):
            manifest = Path(folder) / "operations.json"
            manifest.write_text(json.dumps([subject]))
            args = ["auto", "isolated", "--action", action, "--subjects", str(manifest)]
            terms = [self.peer, "1", self.payload["valid_from"], self.payload["valid_until"]]
            body = cli.run(["question", *args, "--terms", *terms, "--option-b"])
            sql(f"UPDATE comment SET content=$q${body}$q$ WHERE id='{self.qid}';"
                f"UPDATE comment SET content='B 比较自然，就用 B。' WHERE id='{self.aid}'")
            binding = cli.run(["bind", *args])
            self.assertEqual(binding["status"], "bound", binding)
            with self.assertRaises(PermissionError):
                cli.client.run_delegated(action, subject, nonce, effect)
            self.review(binding["review_digest"])
            with self.assertRaises(PermissionError):
                cli.client.run_delegated(action, subject, "", effect)
            with self.assertRaises(PermissionError):
                cli.client.run_protected(action, subject, effect)
            cli.client.run_delegated(action, subject, nonce, effect)
            with self.assertRaises(PermissionError):
                cli.client.run_delegated(action, subject, fixture.digest(uid()), effect)
            self.assertEqual(challenges, [execution])
            self.assertEqual(effects, [execution])
            receipt = cli.run(["receipt", *args, "--intent", execution])
            self.assertEqual(receipt["status"], "writer_returned")
            self.assertEqual(receipt["remaining"], 0)

    def test_episode_acceptance(self):
        import runpy
        # Stage only the sibling repository's synthetic test, entrypoint and workflow.
        repo=ROOT.parent.parent/"fanren-work"
        if not (repo/"tests/test_episode_delivery.py").exists():
            self.skipTest("stage the matching fanren-work workflow and tests")
        suite=runpy.run_path(str(repo/"tests/test_episode_delivery.py"))["EpisodeDeliveryTests"]()
        suite.setUp()
        self.addCleanup(suite.doCleanups)
        coords=dict(workspace_id=self.ws,project_id=self.proj,issue_id=self.card)
        suite.request.update(deliverable_kind="episode_delivery", multica=coords)
        with patch.object(subprocess,"run",fixture.run):
            suite.collect(suite.manifest(suite.initialize()["action"]["id"]))
        module=runpy.run_path(str(suite.repo/"workflows/episode-delivery/workflow.py"))
        module["accept_episode"].__globals__["writer"]=lambda: vars(cli.client)
        record=suite.decision()
        raw=suite.json_bytes(record)
        sha=fixture.sha256(raw).hexdigest()
        suite.state.with_name(suite.state.name+".owner-"+sha+".json").write_bytes(raw)
        request=SimpleNamespace(command="decide", state=str(suite.state), project_root=None,
                                step="owner_acceptance", choice="accept", evidence="sha256:"+sha)
        subject=dict(operation_id=record["task_id"],resource=record["unit_id"],version=record["result_sha256"],
                     owner_sha256=sha,input_sha256=module["digest"](suite.request),**coords)
        with self.assertRaises(PermissionError):
            module["execute"](request)
        manifest=suite.write_json("operations.json",[subject])
        args=["auto","isolated","--action","episode.accept","--subjects",str(manifest)]
        question=cli.run(["question",*args,"--terms",self.peer,"1",self.payload["valid_from"],self.payload["valid_until"]])
        sql(f"UPDATE comment SET content=$q${question}$q$ WHERE id='{self.qid}'")
        binding=cli.run(["bind",*args])
        review=self.review(binding["review_digest"])
        from decision_loop import writers
        with patch.dict(writers.WRITERS,{"episode.accept":suite.repo/"workflows/episode-delivery/workflow.py"}):
            self.auto_followup("choice",external=(binding, review, subject, dict(state=request.state,evidence=request.evidence)))
        result=module["execute"](request)
        self.assertEqual(result["step"],"accepted")
        self.assertEqual(module["execute"](request)["acceptance_execution"],result["acceptance_execution"])
        outcome=cli.run(["receipt",*args,"--intent",result["acceptance_execution"]])
        self.assertEqual((outcome["status"],outcome["remaining"]),("writer_returned",0))

    def test_linked_feedback_continuation(self):
        from decision_loop.checkpoint import Checkpoint
        from decision_loop.reply import record_reply
        classify = cli.reply_client.classify
        prompt, answer = "试听反馈如何？", "完整，但不清晰"
        question, response = "是否继续核对这次反馈？", "可以，先核对再处理"
        q, a = uid(), uid()
        sql(f"""UPDATE comment SET content='{prompt}' WHERE id='{self.qid}';
          UPDATE comment SET content='{answer}' WHERE id='{self.aid}';
          INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,source_task_id,content,parent_id,created_at,updated_at)
          VALUES ('{q}','{self.ws}','{self.card}','agent','{self.agent}','{self.task}','{question}','{self.aid}',
                  now()-interval '30 seconds',now()-interval '30 seconds'),
                 ('{a}','{self.ws}','{self.card}','member','{self.owner}',null,'{response}','{q}',
                  now()-interval '20 seconds',now()-interval '20 seconds');""")
        def refs(qid, aid, text, reply):
            return dict(question_id=qid, answer_id=aid, question_revision=1, answer_revision=1,
                        question_sha=fixture.digest(text), answer_sha=fixture.digest(reply))
        prior = refs(self.qid, self.aid, prompt, answer)
        link = dict(reply=refs(q,a,question,response), prior=prior, prior_kind="feedback")
        with TemporaryDirectory() as tmp:
            cp = Checkpoint(Path(tmp)/"case.db", workspace_id=self.ws, project_id=self.proj, issue_id=self.card,
                            checkpoint_id="review", caller_scope="multica-agent-"+self.agent)
            with self.assertRaises(ValueError):
                record_reply(cp, "continuation", link, classify)
            event = record_reply(cp, "feedback", prior, classify)
            self.assertEqual(event["polarity"], "mixed")
            self.assertEqual(event["aspects"][1], dict(text="不清晰", polarity="negative"))
            result = record_reply(cp, "continuation", link, classify)
            self.assertEqual(result["prior_operation"], event["operation_id"])
            self.assertEqual(result["outcome"], "receipt_checked")
            self.assertFalse(result["execution_authorized"])
            self.assertEqual(record_reply(cp,"continuation",link,classify,read=True)["operation_id"], result["operation_id"])
            sql(f"UPDATE comment SET deleted_at=now() WHERE id='{self.aid}'")
            with self.assertRaises(ValueError):
                record_reply(cp,"continuation",link,classify,read=True)
            self.assertEqual(len(cp.entries("reply-continuation")), 1)

    def test_auto_sample(self):
        from decision_loop import sample
        signed=uid()
        proof=dict(issue_id=self.card,owner_comment=signed,receipt_sha256="d"*64)
        encode=cli.client.canonical
        digest=lambda raw:fixture.sha256(raw).hexdigest()
        subject=dict(operation_id=signed,resource=self.card,issue_id=self.card,receipt_sha256=proof["receipt_sha256"],
                     version=digest(encode(proof)))
        execution=cli.client.operation("sample.adopt",subject,self.proj)
        nonce=fixture.digest(uid())
        applied=[]
        def process(cmd,**kw):
            if cmd[0]!="/usr/bin/openssl":
                return fixture.reader(cmd,**kw)
            self.assertEqual(kw["input"],f"guard.dispatch/v1\n{nonce}\n{self.task}\n{execution}".encode())
            return subprocess.CompletedProcess(cmd,0,stdout=b"isolated")
        def main(root,release,mode,issue,*,continuation):
            continuation.verify(dict(project_id=self.proj),proof)
            def commit(signature,task):
                self.assertEqual((signature,task),(b64encode(b"isolated").decode(),self.task))
                applied.append(issue)
            if mode=="adopt-role":
                continuation.delegate("sample.adopt",subject,nonce,commit)
            return dict(issue_id=issue,receipt=signed,internal_only=True,index_sha256="b"*64,
                        status="already_applied" if applied else "preview")
        stub=SimpleNamespace(main=main,encode=encode,digest=digest)
        with patch.object(subprocess,"run",side_effect=process), patch.object(sample,"_load",return_value=(stub,"synthetic")):
            self.external_case("sample.adopt","isolated",subject,
                               dict(issue=self.card,release="c"*64,owner_comment=signed))
        self.assertEqual(applied,[self.card])

    def test_auto_freeze(self):
        import runpy
        from contextlib import chdir
        from decision_loop import writers
        code=runpy.run_path(str(ROOT.parent/"deployment/fanren-audio/freeze_script.py"))["run"].__globals__
        workspace=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(chdir(workspace))
        marker=workspace/".multica"/"daemon_task_context.json"
        marker.parent.mkdir()
        marker.write_text(json.dumps(dict(managed_by="multica-daemon-task",issue_id=self.card,agent_id=self.agent)))
        parent,asset=uid(),uid()
        data=b"synthetic script"
        inputs=dict(parent=parent,attachment=asset,sha=fixture.sha256(data).hexdigest(),version="v1")
        sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content)
                VALUES ('{parent}','{self.ws}','{self.card}','member','{self.owner}','script')""")
        meta=dict(id=asset,issue_id=self.card,workspace_id=self.ws,comment_id=parent,
                  uploader_id=self.owner,uploader_type="member",size_bytes=len(data),filename="test.txt")
        def native(actor,token,*args):
            if args[:2]==("issue","runs"):
                return [dict(id=self.task,kind="direct",agent_id=self.agent,issue_id=self.card,
                             workspace_id=self.ws,status="running")]
            if args[:2]==("attachment","download"):
                path=Path(args[-1])/"test.txt"
                path.write_bytes(data)
                return dict(id=asset,filename=path.name,path=str(path),size=str(len(data)))
            if args[:3]==("issue","comment","list"):
                where = f"issue_id='{self.card}'" if "--thread" not in args else f"id='{parent}' OR parent_id='{parent}'"
                rows=json.loads(sql(f"SELECT json_agg(c) FROM comment c WHERE {where}"))
                next(r for r in rows if r["id"]==parent)["attachments"]=[meta]
                return rows
            if args[:3]==("issue","comment","add"):
                self.assertEqual(args[5],parent)
                sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,parent_id,source_task_id)
                  VALUES ('{uid()}','{self.ws}','{self.card}','agent','{self.agent}',$q${args[7]}$q$,'{parent}','{self.task}')""")
                return {}
            if args[0]=="project":
                return dict(workspace_id=self.ws,id=self.proj,lead_type="agent",lead_id=self.agent)
            return dict(id=self.card,workspace_id=self.ws,project_id=self.proj,assignee_type="agent",
                        assignee_id=self.agent,status_category="in_progress")
        code["native"]=native
        code["guard"]=cli.client
        subject,=code["run"]("plan",**inputs)
        with patch.object(writers,"_load",return_value=code):
            self.external_case("artifact.freeze","internal_script_freeze",subject,inputs)
        self.assertEqual(sql(f"SELECT count(*) FROM comment WHERE issue_id='{self.card}' AND content LIKE 'SCRIPT-FREEZE/1 %'"),"1")

    def test_auto_cover(self):
        from decision_loop import writers
        import runpy
        path=ROOT.parent/"deployment/fanren-cover/test_cover_index.py"
        with patch.object(sys,"path",[str(path.parent),*sys.path]):
            case=runpy.run_path(str(path))["Index"]()
        case.setUp()
        self.addCleanup(case.doCleanups)
        m=case.setUp.__globals__["writer"]
        case.project.update(workspace_id=self.ws,id=self.proj,lead_id=self.agent)
        case.issue.update(workspace_id=self.ws,id=self.card,project_id=self.proj,assignee_id=self.agent)
        case.row["issue_id"]=self.card
        (case.home/"policy.json").write_text(json.dumps(dict(workspace=self.ws,project=self.proj,
            designer=case.row["author_id"],lead=self.agent)))
        inputs=dict(zip(("episode","version","comment","asset"),case.args[:4]))
        subject,=m.run("plan",guard=cli.client,**inputs)
        with patch.object(writers,"_load",return_value=vars(m)):
            self.external_case("cover.adopt","episode_cover_only",subject,dict(inputs,previous_index=None))
        self.assertTrue(case.path.exists())

    def external_case(self,action,purpose,subject,inputs):
        manifest=Path(self.enterContext(TemporaryDirectory()))/"operations.json"
        manifest.write_text(json.dumps([subject]))
        args=["auto",purpose,"--action",action,"--subjects",str(manifest)]
        question=cli.run(["question",*args,"--terms",self.peer,"1",self.payload["valid_from"],self.payload["valid_until"]])
        sql(f"UPDATE comment SET content=$q${question}$q$ WHERE id='{self.qid}'")
        binding=cli.run(["bind",*args])
        review=self.review(binding["review_digest"])
        self.auto_followup("choice",external=(binding,review,subject,inputs),action=action,purpose=purpose)

    def test_auto_choice(self):
        self.auto_followup("choice")

    def test_auto_feedback(self):
        self.auto_followup("feedback")

    def test_auto_revoked(self):
        self.auto_followup("choice", "revoked")

    def test_auto_changed_condition(self):
        self.auto_followup("feedback", "change")

    def auto_followup(self, kind, failure=None, external=None, action="episode.accept", purpose="isolated"):
        from decision_loop.checkpoint import Checkpoint
        from decision_loop.reply import record_reply, plan_question, continue_verified
        from decision_loop.receipt import ReceiptContext, NativeReceiptError
        from unittest.mock import Mock
        cp = Checkpoint(Path(self.enterContext(TemporaryDirectory()))/"ledger.db",
                        workspace_id=self.ws, project_id=self.proj, issue_id=self.card,
                        checkpoint_id="native",caller_scope="multica-agent-"+self.agent)
        classify=cli.reply_client.classify
        def pair(question,answer,parent=None):
            q,a=uid(),uid()
            sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,parent_id,created_at)
              VALUES ('{q}','{self.ws}','{self.card}','agent','{self.agent}',$q${question}$q$,'{self.task}',
                      nullif('{parent or ""}','')::uuid,clock_timestamp());
              INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,parent_id,created_at)
              VALUES ('{a}','{self.ws}','{self.card}','member','{self.owner}','{answer}','{q}',clock_timestamp());""")
            return dict(question_id=q,answer_id=a,question_revision=1,answer_revision=1,
                        question_sha=fixture.digest(question),answer_sha=fixture.digest(answer))
        inputs=None
        if external:
            grant,review,subject,inputs=external
            execution=cli.client.operation(action,subject,self.proj)
            version=fixture.sha256(cli.client.canonical([execution])).hexdigest()
        else:
            grant=self.call(self.request)
            review=self.review(grant["review_digest"])
            version=self.payload["candidate"]
        prior=(pair(f"候选 {version} 的验收反馈如何？","完整，清晰") if kind=="feedback" else
               pair("选哪一个？\nCANDIDATES/1 "+json.dumps([dict(id=version,label="B"),dict(id="other",label="A")]),"采用 B"))
        event=record_reply(cp,kind,prior,classify)
        plan=dict(action="qualification.register",candidate=version,purpose="isolated",intent=uid(),
                  scope=self.key,prior=event["operation_id"],review=review["id"],review_sha=review["sha"])
        if external:
            from decision_loop.reply import inputs_hash
            plan.update(action=action,purpose=purpose,intent=execution,inputs_sha=inputs_hash(inputs))
        question=plan_question(event,plan)
        reply=pair(question,"可以，先核对再处理",prior["answer_id"])
        link=dict(prior_kind=kind,prior=prior,reply=reply)
        ctx=ReceiptContext(self.ws,self.card,self.agent,self.task,inputs["parent"] if external and action=="artifact.freeze" else reply["answer_id"])
        api=Mock()
        api.bind.return_value=ctx
        api.comments.side_effect=lambda _:json.loads(sql(f"SELECT json_agg(c) FROM comment c WHERE issue_id='{self.card}'"))
        api.runs.return_value=[dict(id=self.task,agent_id=self.agent,trigger_comment_id=ctx.parent_id)]
        def post(_,key,body):
            sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,parent_id)
              VALUES ('{uid()}','{self.ws}','{self.card}','agent','{self.agent}',$q${body}$q$,'{self.task}','{ctx.parent_id}')""")
            raise NativeReceiptError("lost note response")
        api.add_comment.side_effect=post
        runtime=SimpleNamespace(context=ctx,native=api,checkpoint=cp)
        from functools import partial
        def resume():
            return continue_verified(runtime,link,partial(classify,include_plan=True),cli,inputs=inputs)
        if failure=="revoked":
            sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,parent_id,content)
                VALUES ('{uid()}','{self.ws}','{self.card}','member','{self.owner}','{self.aid}','取消之前的授权')""")
            self.assertEqual(resume()["outcome"],"held")
            self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{self.key}'"),"0")
            api.add_comment.assert_not_called()
            return
        original=cli.client.request.side_effect
        def lost(token,req):
            response=original(token,req)
            if failure=="change" and req["mode"]=="prepare":
                sql(f"UPDATE comment SET content='不清晰',revision=2,updated_at=clock_timestamp() WHERE id='{prior['answer_id']}'")
            if req["mode"]==("report" if external else "consume"):
                raise TimeoutError()
            return response
        cli.client.request.side_effect=lost
        if failure=="change":
            with self.assertRaises(ValueError):
                resume()
            self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{self.key}'"),"0")
            api.add_comment.assert_not_called()
            return
        result=resume()
        self.assertEqual(result["outcome"],"completed" if external else "registered",result)
        self.assertEqual(result["handoff"]["status"],"awaiting_review")
        self.assertEqual(resume(),result)
        self.assertEqual(api.add_comment.call_count,1)
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{self.key}'"),"1")
        from decision_loop.handoff import recover
        verdict=dict(execution=result["execution"],result_id=result["handoff"]["result_id"],
                     scope=self.key,conclusion="isolated evidence verified",missing="none",next="return")
        final=recover(runtime,result["execution"],review=verdict)
        self.assertEqual(final["status"],"returned")
        self.assertEqual(recover(runtime,result["execution"]),final)
        self.assertEqual(api.add_comment.call_count,3)
        sql(f"UPDATE comment SET content='暂缓',revision=2,updated_at=clock_timestamp() WHERE id='{reply['answer_id']}'")
        with self.assertRaises(ValueError):
            resume()
        self.assertEqual(api.add_comment.call_count,3)

    def test_cover_continuation(self):
        sys.path.insert(0, str(ROOT.parent / "deployment/fanren-cover"))
        self.addCleanup(sys.path.pop, 0)
        import cover_cycle as cover

        host = object.__new__(cover.Host)
        host.agent, host.run, host.issue, host.source = self.agent, self.task, self.card, uid()
        host.policy = dict(lead=self.agent, workspace=self.ws, project=self.proj, designer=uid(), entry="cover-cycle")
        dispatch = uid()
        data = dict(parent=None, run=self.task, plan=dict(brief=uid(), limit=1, method="layout"),
                    context=dict(unit="fixture", verification=uid(), asset=uid(), source=host.source,
                                 next_version="fixture-v2"))
        slot = dict(dispatch=dispatch, data=data, round=1, state="posted", delivery=None, returned=None)
        host.slots = {host.source: slot}
        text = cover.dispatch_text(host.policy, data, 1)
        sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,source_task_id,content,created_at,updated_at)
          VALUES ('{dispatch}','{self.ws}','{self.card}','agent','{self.agent}','{self.task}',$d${text}$d$,
                  now()-interval '3 minutes',now()-interval '3 minutes');
          UPDATE comment SET content='是否继续核对本次封面交接回执？',parent_id='{dispatch}' WHERE id='{self.qid}';""")

        def reload_thread():
            rows = json.loads(sql(f"SELECT json_agg(c) FROM comment c WHERE issue_id='{self.card}'"))
            host.thread = SimpleNamespace(comments={r["id"]:r for r in rows},
                                          in_scope=lambda r: r["issue_id"] == self.card and r["workspace_id"] == self.ws)

        with patch.object(cover, "continuation_reply", side_effect=lambda aid: cli.reply_client.classify("continuation", aid)):
            for answer, expected in (("可以，先核对再处理", "receipt_checked"),("按你的建议继续推进", "receipt_checked"),("继续。", "receipt_checked"), ("可以，但先不要执行", "paused"),
                                     ("不同意", "declined"), ("只批准一次", "scope_review")):
                sql(f"UPDATE comment SET content='{answer}' WHERE id='{self.aid}'")
                reload_thread()
                result = host.inspect_continuation(self.aid)
                self.assertEqual(result["status"], expected)
                self.assertEqual("ledger_state" in result, expected == "receipt_checked")
                self.assertFalse(result["execution_authorized"])
            sql(f"UPDATE member SET role='member' WHERE user_id='{self.owner}'")
            with self.assertRaises(ValueError):
                host.inspect_continuation(self.aid)
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.origin WHERE issue_id='{self.card}'"), "0")


if __name__ == "__main__":
    unittest.main()
