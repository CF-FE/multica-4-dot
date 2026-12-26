"""Only for the disposable PostgreSQL container created by check-native-sources.sh."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import tempfile
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1] / "deployment/fanren-audio/qualification"))
sys.path.append(str(Path(__file__).resolve().parents[1]))
import authority as guard
import native_qualification as cli

run = subprocess.run


def uid():
    return str(uuid4())


def digest(value):
    return sha256(value.encode()).hexdigest()


def psql(statement, role):
    return run(["docker", "exec", "-i", "guard-native-test", "psql", "-U", role, "-d", "synthetic",
                "-XqAtw", "-v", "ON_ERROR_STOP=1"], input=statement, capture_output=True, check=True)


def sql(statement):
    return psql(statement.encode(), "multica").stdout.decode().strip()


def reader(cmd, **kwargs):
    assert cmd[0] == "psql", "unexpected external command"
    return psql(kwargs["input"], "release_guard_reader")


def question(payload):
    return "是否同意以下限定授权？\nAUTHZ-REQUEST/1 " + json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@unittest.skipUnless(os.getenv("GUARD_SYNTHETIC") == "1", "requires isolated database")
class Enrollment(unittest.TestCase):
    def setUp(self):
        self.assertEqual(sql("select current_database()"), "synthetic")
        self.ws, self.proj, self.card, self.agent, self.owner, self.peer, self.task, self.qid, self.aid = (
            uid() for _ in range(9))
        self.token = "mat_" + digest(uid())[:40]
        self.key = "native_" + UUID(self.aid).hex
        now = datetime.now(timezone.utc)

        def iso(offset):
            return (now + timedelta(seconds=offset)).strftime("%Y-%m-%dT%H:%M:%SZ")

        self.payload = dict(workspace=self.ws, project=self.proj, issue=self.card, agent=self.agent,
                            reviewer=self.peer, action="qualification.register", purpose="isolated",
                            candidate="a"*64, max_uses=2, valid_from=iso(-300), valid_until=iso(1800))
        self.request = dict(mode="bind_source", task=self.task, action=self.payload["action"],
                            candidate=self.payload["candidate"], purpose=self.payload["purpose"])
        # Same member may own the MAT. It is the original reply's author_type that matters.
        sql(f"""
          INSERT INTO project VALUES ('{self.proj}','{self.ws}','agent','{self.agent}','workspace',NULL);
          INSERT INTO issue VALUES ('{self.card}','{self.ws}','{self.proj}','agent','{self.agent}','in_progress',1);
          INSERT INTO agent VALUES ('{self.agent}','{self.ws}',NULL,NULL),('{self.peer}','{self.ws}',NULL,NULL);
          INSERT INTO member(workspace_id,user_id,role) VALUES ('{self.ws}','{self.owner}','owner');
          INSERT INTO agent_task_queue VALUES ('{self.task}','{self.card}','{self.agent}','running',now()-interval '4 minutes',NULL);
          INSERT INTO task_token(token_hash,task_id,workspace_id,user_id,agent_id,expires_at)
           VALUES ('{digest(self.token)}','{self.task}','{self.ws}','{self.owner}','{self.agent}',now()+interval '1 hour');
          SELECT guard_evidence.enable_native('{self.ws}');
          INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,created_at,updated_at)
            VALUES ('{self.qid}','{self.ws}','{self.card}','agent','{self.agent}',$q${question(self.payload)}$q$,
                    '{self.task}',now()-interval '2 minutes',now()-interval '2 minutes');
          INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,parent_id,created_at,updated_at)
            VALUES ('{self.aid}','{self.ws}','{self.card}','member','{self.owner}','可以','{self.qid}',
                    now()-interval '1 minute',now()-interval '1 minute');""")
        # Only network visibility and the process transport are mocked. Every Guard query
        # below uses the deployed reader role, including discovery, enrollment and binding.
        for mock in (patch.object(guard.native, "allowed", return_value=True),
                     patch.object(guard.native.subprocess, "run", side_effect=reader)):
            mock.start()
            self.addCleanup(mock.stop)

    def call(self, request):
        return guard.authorize(request, self.token)

    def bind(self):
        return self.call(self.request)

    def review(self, review_digest, author=None):
        rid, rt = uid(), uid()
        body = "/note\n\nQUALIFICATION-REVIEW/1 " + review_digest
        agent = author or self.peer
        sql(f"""BEGIN; INSERT INTO agent_task_queue VALUES ('{rt}','{self.card}','{agent}','completed',now()-interval '2 seconds',now());
                INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,source_task_id,content)
                VALUES ('{rid}','{self.ws}','{self.card}','agent','{agent}','{rt}',$q${body}$q$);COMMIT;""")
        return dict(id=rid, revision=1, sha=digest(body))

    def prepare_request(self, evidence):
        return dict(scope=self.key, task=self.task, mode="prepare", version=None, ticket=None,
                    execution=uid(), references=dict(review=evidence))

    def prepare(self, req):
        answer = self.call(req)
        self.assertEqual(answer["result"], "prepared", answer.get("reasons"))
        return dict(req, mode="consume", version=answer["version"], ticket=answer["ticket"])

    def assert_binding(self, data, channel):
        self.assertEqual(data["scope"], self.key)
        self.assertEqual(data["source_id"], self.aid)
        self.assertEqual(data["channel"], channel)
        self.assertRegex(data["review_digest"], "^[0-9a-f]{64}$")
        self.assertNotIn("ticket", data)

    def test_wrong_source_and_scope(self):
        q = f"UPDATE comment SET {{}} WHERE id='{self.qid}'"
        a = f"UPDATE comment SET {{}} WHERE id='{self.aid}'"
        changes = [
            (q.format("source_task_id=NULL"), q.format(f"source_task_id='{self.task}'")),
            (q.format("revision=2"), q.format("revision=1")),
            (a.format("revision=2"), a.format("revision=1")),
            (a.format("parent_id=NULL"), a.format(f"parent_id='{self.qid}'")),
            (a.format("deleted_at=now()"), a.format("deleted_at=NULL")),
            (a.format("content='采用 B'"), a.format("content='可以'")),
            (a.format("content='可以，另有条件'"), a.format("content='可以'")),
            (a.format("author_type='agent'"), a.format("author_type='member'")),
            (a.format(f"author_id='{uid()}'"), a.format(f"author_id='{self.owner}'")),
            (f"UPDATE member SET role='member' WHERE user_id='{self.owner}'",
             f"UPDATE member SET role='owner' WHERE user_id='{self.owner}'"),
            (f"UPDATE issue SET project_id='{uid()}' WHERE id='{self.card}'",
             f"UPDATE issue SET project_id='{self.proj}' WHERE id='{self.card}'"),
            (f"INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id) "
             f"SELECT gen_random_uuid(),workspace_id,issue_id,author_type,author_id,content,source_task_id "
             f"FROM comment WHERE id='{self.qid}'",
             f"DELETE FROM comment WHERE issue_id='{self.card}' AND id NOT IN ('{self.qid}','{self.aid}')"),
            (f"INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,parent_id,content) "
             f"VALUES(gen_random_uuid(),'{self.ws}','{self.card}','member','{self.owner}','{self.qid}','不同意')",
             f"DELETE FROM comment WHERE parent_id='{self.qid}' AND id<>'{self.aid}'"),
        ]
        for invalid in (dict(project=uid()), dict(workspace=uid()), dict(issue=uid()), dict(agent=uid()),
                        dict(reviewer=self.agent), dict(candidate="b"*64), dict(purpose="other"),
                        dict(independent=False), dict(approver=self.owner), dict(max_uses=0),
                        dict(valid_until="2000-01-01T00:00:00Z")):
            changes.append((q.format(f"content=$q${question(self.payload | invalid)}$q$"),
                            q.format(f"content=$q${question(self.payload)}$q$")))
        for wrong, restore in changes:
            with self.subTest(mutation=wrong[:90]):
                sql(wrong)
                result = self.bind()
                self.assertTrue(result is None or result.get("status") == "blocked", result)
                self.assertEqual(sql(f"SELECT count(*) FROM release_guard.origin WHERE issue_id='{self.card}'"), "0")
                sql(restore)
        self.assertEqual(self.bind()["status"], "bound")

    def test_reply_context(self):
        with patch.dict(os.environ,MULTICA_AGENT_ID=self.agent), \
             patch.object(cli.client,"request",side_effect=lambda t,r:self.call(r)), \
             patch.object(cli.client,"native_identity",return_value=(self.task,self.token)):
            for kind,prompt,answer,label in [
                ("approval","是否同意限定授权？","可以。","yes"),
                ("feedback","试听是否完整清晰？","完整，清晰","feedback"),
                ("feedback","试听反馈如何？","整体完整，清晰，尾音完整。","feedback"),
                ("choice","选方案一还是方案二？","采用第二种","select"),
                ("choice","选方案一还是方案二？","方案二","select"),
                ("choice","选 A 还是 B？","B 比较自然，就用 B","select"),
                ("choice","选择 A 或 B？","采用 B","select"),
                ("continuation","是否继续核对？","继续","yes"),
                ("stop","是否停止？","撤销","revoke"),
                ("adoption","采用 A 还是 B？","采用 B","select"),
                ("approval","是否登记？","可以，但先不要执行","pause"),
                ("continuation","是否继续？","不同意","reject")]:
                sql(f"UPDATE comment SET content='{prompt}' WHERE id='{self.qid}';"
                    f"UPDATE comment SET content='{answer}' WHERE id='{self.aid}'")
                out=cli.run(["intent",kind,self.aid])
                self.assertEqual(out["intent"],label,out)
                self.assertEqual(out["answer_sha"],digest(answer))
                self.assertFalse(out["execution_authorized"])
                self.assertNotIn("answer",out)
                if kind in ("choice","feedback"):
                    from decision_loop.checkpoint import Checkpoint
                    from decision_loop.reply import record_reply
                    with tempfile.TemporaryDirectory() as folder:
                        cp=Checkpoint(Path(folder)/"test.db",workspace_id=self.ws,project_id=self.proj,
                            issue_id=self.card,checkpoint_id="review",caller_scope="multica-agent-"+self.agent)
                        refs=dict(question_id=self.qid,answer_id=self.aid,question_revision=1,answer_revision=1,
                                  question_sha=digest(prompt),answer_sha=digest(answer))
                        event=record_reply(cp,kind,refs,cli.reply_client.classify)
                        self.assertEqual(event["status"],"recorded")
                        self.assertEqual(event["operation_id"],record_reply(cp,kind,refs,cli.reply_client.classify,read=True)["operation_id"])
                        self.assertEqual(event["option"], ("方案二" if "方案" in prompt else "B") if kind=="choice" else None)
            sql(f"UPDATE comment SET revision=2 WHERE id='{self.aid}'")
            self.assertEqual(cli.run(["intent","approval",self.aid])["intent"],"unknown")

    def test_revision_chain(self):
        def intent():
            return self.call(dict(mode="reply_intent",task=self.task,kind="choice",answer_id=self.aid))
        sql(f"""UPDATE comment SET content='选 B 还是 A？' WHERE id='{self.qid}';
                UPDATE comment SET content='采用第二种',revision=2,updated_at=clock_timestamp() WHERE id='{self.aid}'""")
        self.assertEqual((intent()["option"],intent()["answer_revision"]),("A",2))
        sql(f"UPDATE comment SET content='采用 B',revision=3,updated_at=clock_timestamp() WHERE id='{self.aid}'")
        self.assertEqual(intent()["option"],"B")
        sql(f"UPDATE comment SET content='选 A 还是 B？',revision=2,updated_at=clock_timestamp() WHERE id='{self.qid}'")
        self.assertIsNone(intent())
        sql(f"UPDATE comment SET content='选 B',revision=4,updated_at=clock_timestamp() WHERE id='{self.aid}'")
        self.assertIsNone(intent())

    def test_verified_edit_before_binding(self):
        sql(f"UPDATE comment SET content='同意。',revision=2,updated_at=now()-interval '30 seconds' WHERE id='{self.aid}'")
        first=self.bind()
        self.assertEqual(first["status"],"bound")
        self.assertEqual(self.bind()["status"],"unchanged")
        req=self.prepare_request(self.review(first["review_digest"]))
        pending=self.prepare(req)
        sql(f"UPDATE comment SET content='撤销',revision=3,updated_at=clock_timestamp() WHERE id='{self.aid}'")
        self.assertEqual(self.call(pending)["result"],"blocked")
        self.assertEqual(self.bind()["status"],"blocked")

    def test_advisory_cannot_issue(self):
        sql(f"UPDATE comment SET content='建议按这个办，暂时别开工' WHERE id='{self.aid}'")
        with patch.dict(os.environ,MULTICA_AGENT_ID=self.agent), \
             patch.object(cli.client,"request",side_effect=lambda t,r:self.call(r)), \
             patch.object(cli.client,"native_identity",return_value=(self.task,self.token)), \
             patch("semantic.classify",return_value="approve") as assess:
            args=["bind",self.payload["candidate"],self.payload["purpose"]]
            result=cli.run(args)
            self.assertEqual(result["status"],"blocked")
            self.assertEqual(result["diagnostic"]["source"],"advisory")
            self.assertFalse(result["diagnostic"]["execution_authorized"])
            assess.return_value="unknown"
            self.assertEqual(cli.run(args)["diagnostic"]["intent"],"unknown")
            sql(f"UPDATE comment SET content='可以，但先不要执行' WHERE id='{self.aid}'")
            self.assertEqual(cli.run(args)["intent"],"pause")
            self.assertEqual(assess.call_count,2)
            self.assertEqual(sql(f"SELECT count(*) FROM release_guard.origin WHERE issue_id='{self.card}'"),"0")

    def test_first_take_without_prior_issue(self):
        self.first_take(revoke=False)

    def test_first_take_lost_run(self):
        self.first_take(revoke=True)

    def first_take(self, revoke):
        # Only synthetic actors, one issue and a historical business identifier.
        take = dict(cli.client.T001_SUBJECT, workspace_id=self.ws, project_id=self.proj,
                    issue_id=self.card, grant_id=uid())
        execution = uid() if revoke else cli.client.T001_EXECUTION
        with patch.object(cli.client, "T001_SUBJECT", take), \
             patch.object(cli.client, "T001_EXECUTION", execution), \
             patch.object(guard, "T001_WRITER", self.agent), \
             patch.object(guard, "T001_UNTIL", self.payload["valid_until"]):
            action = "recording.produce"
            self.assertEqual(cli.client.operation(action, take, self.proj), execution)
            self.request.update(action=action, purpose="episode_first_take",
                                candidate=digest(json.dumps([execution])))
            doc = dict(self.payload, max_uses=1, subjects=[take], executions=[execution])
            for k in ("action","purpose","candidate"):
                doc[k] = self.request[k]
            q, answer = uid(), uid()
            sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,created_at)
                     VALUES ('{q}','{self.ws}','{self.card}','agent','{self.agent}',$q${question(doc)}$q$,'{self.task}',now()-interval '1 minute');
                     INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,parent_id)
                     VALUES ('{answer}','{self.ws}','{self.card}','member','{self.owner}','同意','{q}');""")
            bound = self.bind()
            self.assertEqual(bound["status"], "bound", bound)
            req = dict(self.prepare_request(self.review(bound["review_digest"])),
                       scope=bound["scope"], execution=execution)
            once = self.prepare(req)
            if revoke:
                sql(f"UPDATE agent_task_queue SET status='completed',completed_at=now() WHERE id='{self.task}'")
                self.assertIsNone(self.call(once))
                self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE execution='{execution}'"), "0")
                return
            with ThreadPoolExecutor(2) as pool:
                results = list(pool.map(lambda _: self.call(once), range(2)))
            self.assertCountEqual([r["result"] for r in results], ["committed", "blocked"])
            receipt = self.call(dict(mode="receipt", scope=bound["scope"], task=self.task, execution=execution))
            self.assertEqual((receipt["status"], receipt["remaining"]), ("unknown", 0))
            self.assertEqual(self.call(req)["result"], "blocked")
            self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE execution='{execution}'"), "1")

    def test_native_effects(self):
        subject = dict(resource="sample-B", version="v1", operation_id="intent")
        actor = dict(MULTICA_AGENT_ID=self.agent)
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, actor), \
                patch.object(cli.client,"request",side_effect=lambda t,r:self.call(r)), \
                patch.object(cli.client,"native_identity",return_value=(self.task,self.token)):
            manifest=Path(folder)/"operations.json"
            manifest.write_text(json.dumps([subject]))
            for action,reply in (("cover.claim","可以，按你的建议执行"), ("media.publish","同意，就按这个办"),
                                 ("artifact.freeze","批准。"), ("cover.adopt","采用 B")):
                args=["auto","isolated","--action",action,"--subjects",str(manifest)]
                terms=[self.peer,"1",self.payload["valid_from"],self.payload["valid_until"]]
                body=cli.run(["question",*args,"--terms",*terms,*(["--option-b"] if action=="cover.adopt" else [])])
                qid,aid=uid(),uid()
                sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,created_at)
                        VALUES ('{qid}','{self.ws}','{self.card}','agent','{self.agent}',$q${body}$q$,'{self.task}',now()-interval '1 minute');
                        INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,parent_id)
                        VALUES ('{aid}','{self.ws}','{self.card}','member','{self.owner}','{reply}','{qid}'),
                        (gen_random_uuid(),'{self.ws}','{self.card}','member','{self.owner}','谢谢。','{qid}');""")
                first=cli.run(["bind",*args])
                self.assertEqual(first["status"],"bound",first)
                discovery=self.call(dict(mode="resolve", task=self.task, action=action))
                self.assertEqual(discovery["minimum"],3 if action=="media.publish" else 2)
                calls=[]
                with self.assertRaises(PermissionError):
                    cli.client.run_protected(action,subject,lambda:calls.append(action))
                self.review(first["review_digest"])
                with self.assertRaises(PermissionError):
                    cli.client.run_protected(action,dict(subject,version="other"),lambda:calls.append(action))
                if action in ("cover.adopt","artifact.freeze"):
                    ctx=cli.client.resolve(action)
                    def accept(op, source, review):
                        self.assertEqual(op,cli.client.operation(action,subject,self.proj))
                        self.assertEqual(source,aid)
                        self.assertEqual(review,ctx[2][0]["review_ref"]["id"])
                        calls.append(action)
                    cli.client.run_attested(action,subject,accept,context=ctx)
                else:
                    cli.client.run_protected(action,subject,lambda:calls.append(action))
                with self.assertRaises(PermissionError):
                    cli.client.run_protected(action,subject,lambda:calls.append(action))
                self.assertEqual(calls,[action])
                execution=cli.client.operation(action,subject,self.proj)
                receipt=cli.run(["receipt",*args,"--intent",execution])
                self.assertEqual(receipt["status"],"writer_returned")
                self.assertEqual(receipt["remaining"],0)

    def test_pause_after_prepare(self):
        first=self.bind()
        pending=self.prepare(self.prepare_request(self.review(first["review_digest"])))
        sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,parent_id,content)
                VALUES(gen_random_uuid(),'{self.ws}','{self.card}','member','{self.owner}','{self.aid}','可以，但先不要执行')""")
        self.assertEqual(self.call(pending)["result"],"blocked")
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{self.key}'"),"0")

    def test_native_client(self):
        def transport(token, payload):
            self.assertEqual(token, self.token)
            return self.call(payload)
        with patch.object(cli.client, "request", side_effect=transport), \
                patch.object(cli.client, "native_identity", return_value=(self.task,self.token)), \
                patch.dict(os.environ, MULTICA_AGENT_ID=self.agent):
            target = [self.payload["candidate"], self.payload["purpose"]]
            terms = [self.peer, "2", self.payload["valid_from"], self.payload["valid_until"]]
            self.assertEqual(cli.run(["question", *target, "--terms", *terms]), question(self.payload))
            first = cli.run(["bind", *target])
            review = self.review(first["review_digest"])
            intent = [*target, "--intent", uid()]
            register = ["register", *intent, "--review", review["id"], review["sha"]]
            result = cli.run(register)
            self.assertEqual(result["status"], "registered")
            self.assertEqual(cli.run(register), result)
            self.assertEqual(cli.run(["receipt", *intent]), result)
            self.assertEqual(result["remaining"], 1)
            self.assertNotIn("ticket", result)

    def test_rejoined_member_does_not_reactivate(self):
        first = self.bind()
        sql(f"UPDATE member SET id=gen_random_uuid() WHERE user_id='{self.owner}'")
        self.assertEqual(self.bind()["status"], "blocked")
        request = self.prepare_request(self.review(first["review_digest"]))
        self.assertEqual(self.call(request)["result"], "blocked")

    def test_reply_roundtrips(self):
        from statistics import median
        from time import perf_counter
        samples = [[],[]]
        def transport(token,request):
            return self.call(request)
        with patch.dict(os.environ,MULTICA_AGENT_ID=self.agent), \
             patch.object(cli.client,"native_identity",return_value=(self.task,self.token)), \
             patch.object(cli.client,"request",side_effect=transport) as send:
            for i in range(5):
                for variant in (i%2,1-i%2):
                    send.reset_mock()
                    start = perf_counter()
                    if variant==0:
                        actor=cli.client.request(self.token,dict(mode="resolve",task=self.task,action="issue.read"))["actor"]
                        self.assertEqual(actor["agent"],self.agent)
                    result=cli.reply_client.classify("approval",self.aid)
                    samples[variant].append((perf_counter()-start)*1000)
                    self.assertEqual(result["intent"],"yes")
                    self.assertEqual(send.call_count,2-variant)
        print("synthetic reply median milliseconds, extra resolve vs combined",*[round(median(s),1) for s in samples])

    def test_claimed_authority_does_not_bypass_native_permissions(self):
        with patch.object(guard.native, "allowed", return_value=False):
            self.assertIsNone(self.bind())
        self.assertIsNone(guard.authorize(self.request, "invalid"))
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.origin WHERE issue_id='{self.card}'"), "0")

    def test_channel_is_audit_only(self):
        sql(f"UPDATE comment SET actor_source='api',source_task_id='{self.task}' WHERE id='{self.aid}'")
        self.assert_binding(self.bind(),"api")
        sql(f"UPDATE comment SET actor_source=NULL WHERE id='{self.aid}'")
        self.assert_binding(self.bind(),"api")

    def test_browser_metadata(self):
        sql(f"UPDATE comment SET actor_source='browser' WHERE id='{self.aid}'")
        self.assert_binding(self.bind(),"browser")

    def test_cli_metadata(self):
        sql(f"UPDATE comment SET actor_source='cli' WHERE id='{self.aid}'")
        self.assert_binding(self.bind(),"cli")

    def test_desktop_metadata(self):
        sql(f"UPDATE comment SET actor_source='desktop' WHERE id='{self.aid}'")
        self.assert_binding(self.bind(),"desktop")

    def test_member_mcp_and_unknown_provenance(self):
        sql(f"""UPDATE member SET role='admin' WHERE user_id='{self.owner}';
                UPDATE comment SET actor_source='mcp',content='同意' WHERE id='{self.aid}';""")
        first = self.bind()
        self.assertEqual(first["status"], "bound")
        self.assert_binding(first, "mcp")
        self.assertEqual(self.bind()["status"], "unchanged")
        sql(f"UPDATE comment SET revision=2 WHERE id='{self.aid}'")
        req = self.prepare_request(self.review(first["review_digest"]))
        self.assertEqual(self.call(req)["result"], "blocked")

    def test_independent_review_replay_and_revocation(self):
        with ThreadPoolExecutor(2) as pool:
            replies = list(pool.map(lambda _: self.bind(), range(2)))
        self.assertEqual(sum(r["status"] == "bound" for r in replies), 1, replies)
        first = next(r for r in replies if r["status"] == "bound")
        self.assert_binding(first, "UNKNOWN")
        again = self.bind()
        self.assertEqual(again["status"], "unchanged")
        self.assert_binding(again, "UNKNOWN")
        h = first["review_digest"]
        self.assertEqual(again["review_digest"], h)
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.sources WHERE scope='{self.key}'"), "1")
        resolved = self.call(dict(mode="resolve", task=self.task, action=self.payload["action"]))
        self.assertEqual([c["id"] for c in resolved["bindings"]], [self.key])
        for wrong in (self.review(h, self.agent), self.review("0"*64)):
            self.assertEqual(self.call(self.prepare_request(wrong))["result"], "blocked")
        req = self.prepare_request(self.review(h))
        once = self.prepare(req)
        self.assertEqual(self.call(once)["remaining"], 1)
        self.assertEqual(self.call(once)["result"], "blocked")
        req.update(execution=uid())
        old = self.prepare(req)
        sql(f"UPDATE member SET role='member' WHERE user_id='{self.owner}'")
        self.assertEqual(self.call(old)["result"], "blocked")
        sql(f"UPDATE member SET role='owner' WHERE user_id='{self.owner}'")
        self.assertEqual(self.call(old)["result"], "blocked")
        sql(f"UPDATE release_guard.origin SET suspended=true WHERE scope='{self.key}'")
        self.assertEqual(self.bind()["status"], "blocked")
        self.assertEqual(sql(f"SELECT suspended FROM release_guard.origin WHERE scope='{self.key}'"), "t")
        self.assertEqual(self.call(req)["result"], "blocked")
        sql(f"UPDATE release_guard.origin SET suspended=false WHERE scope='{self.key}'")
        self.assertEqual(self.call(req)["remaining"], 1)
        sql(f"UPDATE release_guard.ticket SET expires_at=now()-interval '1 second' WHERE execution='{old['execution']}'")
        ready = self.prepare(req)
        self.assertEqual(ready["execution"], old["execution"])
        self.assertEqual(self.call(old)["result"], "blocked")
        revoke = uid()
        sql(f"INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,parent_id,content) "
            f"VALUES('{revoke}','{self.ws}','{self.card}','member','{self.owner}','{self.aid}','请撤销此次授权')")
        self.assertEqual(self.call(ready)["result"], "blocked")
        sql(f"DELETE FROM comment WHERE id='{revoke}'")
        self.assertEqual(self.bind()["status"], "blocked")
        self.assertEqual(self.call(ready)["result"], "blocked")
        self.assertEqual(self.call(req)["result"], "blocked")
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{self.key}'"), "1")


if __name__ == "__main__":
    unittest.main()
