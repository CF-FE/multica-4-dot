import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from decision_loop.checkpoint import Checkpoint
from decision_loop.reply import record_reply


class Reply(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.agent = str(uuid4())
        self.cp = Checkpoint(Path(root.name) / "state.db", workspace_id="ws", project_id="p",
                             issue_id="i", checkpoint_id="one", caller_scope="multica-agent-" + self.agent)
        self.refs = dict(question_id=str(uuid4()), answer_id=str(uuid4()), question_sha="a"*64,
                         answer_sha="b"*64, answer_revision=1, question_revision=2)

    def record(self, kind="choice", read=False, **changes):
        def classify(name, answer):
            self.assertEqual((name, answer), (kind, self.refs["answer_id"]))
            return dict(self.refs, agent=self.agent, workspace="ws", project="p", issue="i", source="native",
                        intent="select", option="B", execution_authorized=False) | changes
        return record_reply(self.cp, kind, self.refs, classify, read=read)

    def test_choice_replay_and_conflict(self):
        with self.assertRaises(ValueError):
            self.record(read=True)
        result = self.record()
        self.assertEqual(self.record(read=True)["operation_id"], result["operation_id"])
        self.assertEqual(self.record(read=True, intent="pause")["status"], "needs_review")
        self.assertEqual(result["status"], "recorded")
        self.assertFalse(result["execution_authorized"])
        self.assertEqual(result, self.record())
        with self.assertRaises(ValueError):
            self.record(option="C")

    def test_numbered_choice_and_revocation(self):
        event = self.record(option="方案二")
        self.assertEqual(event["option"], "方案二")
        self.assertEqual(self.record(option="方案二",read=True), dict(event,status="verified"))
        self.assertEqual(self.record(intent="revoke",option=None,read=True)["status"], "needs_review")
        self.refs["answer_revision"] += 1
        self.refs["answer_sha"] = "d"*64
        changed = self.record(option="alt.v2")
        self.assertNotEqual(event["operation_id"], changed["operation_id"])
        self.assertEqual(len(self.cp.entries("reply-choice")), 2)

    def test_feedback(self):
        result = self.record("feedback", intent="feedback", option=None, polarity="mixed",
                             aspects=[dict(text="完整", polarity="positive"), dict(text="不清晰", polarity="negative")])
        self.assertEqual(result["aspects"][1]["text"], "不清晰")
        self.assertEqual(result["status"], "recorded")
        self.assertFalse(result["execution_authorized"])

    def test_scope_revision_and_uncertainty(self):
        for change in (dict(answer_sha="c"*64), dict(question_revision=3), dict(answer_revision=True),
                       dict(agent=str(uuid4())), dict(issue="x"), dict(workspace="x"), dict(project="x"),
                       dict(execution_authorized=True), dict(question_id=str(uuid4()))):
            with self.assertRaises(ValueError):
                self.record(**change)
        for change in (dict(source="advisory"), dict(intent="pause"), dict(intent="limited"),
                       dict(intent="yes"), dict(intent="unknown"), dict(option=None)):
            self.assertEqual(self.record(**change)["status"], "needs_review")
        self.assertFalse(self.cp.entries("reply-choice"))

    def test_plan_limits(self):
        from decision_loop.reply import plan_question
        version = "a"*64
        original = self.record(option=version)
        plan = dict(action="qualification.register", scope="native_"+"f"*32, candidate=version,
                    purpose="review", intent=str(uuid4()), review=str(uuid4()), review_sha="c"*64,
                    prior=original["operation_id"])
        self.assertIn("CONTINUE/1", plan_question(original,plan))
        for change in (dict(candidate="b"*64),dict(prior=str(uuid4())),dict(action="media.publish"),
                       dict(job_id="T5"),dict(scope="legacy"),dict(command="register")):
            with self.assertRaises(ValueError):
                plan_question(original, plan | change)
        for verdict in ("mixed","negative","conditional"):
            with self.assertRaises(ValueError):
                plan_question(dict(original,intent="feedback",polarity=verdict),plan)

    def test_cross_run_return_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from types import SimpleNamespace
        from decision_loop.runtime import native_note
        from decision_loop.receipt import ReceiptContext
        from unittest.mock import Mock
        api=Mock()
        rows=[]
        api.comments.side_effect=lambda _:list(rows)
        def post(ctx,key,body):
            rows.append(dict(content=body,id=str(uuid4()),type="comment",author_type="agent",
                             author_id=self.agent,issue_id="i",parent_id=None,source_task_id=ctx.run_id,
                             created_at="2026-12-18T10:00:00Z"))
        api.add_comment.side_effect=post
        api.runs.side_effect=lambda _:[dict(id=r["source_task_id"],agent_id=self.agent,
                                            trigger_comment_id=None) for r in rows]
        execution=str(uuid4())
        def recover(_):
            ctx=ReceiptContext("ws","i",self.agent,str(uuid4()),None)
            runtime=SimpleNamespace(native=api,context=ctx,checkpoint=self.cp)
            return native_note(runtime,"qualification-return",execution,dict(execution=execution))
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(recover,range(8)))
        self.assertEqual(api.add_comment.call_count,1)
        self.assertEqual(recover(None)["comment_id"],rows[0]["id"])
