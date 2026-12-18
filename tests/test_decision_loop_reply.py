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
