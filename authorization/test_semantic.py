"""Use a fake DS result with actual v1 digest checks. No external traffic."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

root = Path(__file__).resolve().parent
sys.path[:0] = [str(root), str(root.parent)]
import semantic as s
import reply_client as reply


def suggestion(body):
    return dict(schema_version=1, request_id=body["request_id"], project_id=body["project_id"],
                decision_id="fixture", subject_ref=body["subject_ref"], snapshot=body["snapshot"],
                candidate_digest=body["snapshot"]["candidate_digest"], status="complete", disposition="suggested",
                retrieval={"banks":[]}, answer={"type":"choice","choice":"pause"}, candidate_id="pause",
                parameters={}, input_digest=s._digest(dict(request=dict(body, bank_ids=[]), bank_ids=[], preset=None)))


class Semantics(unittest.TestCase):
    def setUp(self):
        self.project = str(uuid4())
        self.context = {k:str(uuid4()) for k in ("workspace","issue","question_id","answer_id")}
        self.context.update(kind="approval", question_revision=1, answer_revision=1, secret="not on wire")
        for name, mock in [
            ("config",patch.object(s, "CONFIG")),
            ("evaluate",patch.object(s.DecisionServiceREST, "evaluate", side_effect=suggestion)),
            ("env",patch.dict(os.environ, MULTICA_WORKSPACE_ID=self.context["workspace"],
                              MULTICA_AGENT_ID=str(uuid4()), DECISION_AGENT_TOKEN="fixture"))]:
            setattr(self,name,mock.start())
            self.addCleanup(mock.stop)
        self.config.read_bytes.return_value = json.dumps(dict(service="https://mcp.aojiang.online/decision-service"))

    def call(self, reply="可以，但先不要执行"):
        return s.classify("同意采用样板吗", reply, self.project, self.context)

    def test_idempotent_exchange(self):
        self.assertEqual(self.call(), "pause")
        self.call()
        self.context["answer_revision"] += 1
        self.call()
        self.context["kind"] = "adoption"
        self.call()
        a,b,c,d = [call.args[0] for call in self.evaluate.call_args_list]
        self.assertEqual(a,b)
        self.assertEqual(len({x["request_id"] for x in [a,c,d]}),3)
        self.assertEqual(a["recall"],"skip")
        self.assertNotIn("not on wire", json.dumps(a))
        self.assertEqual(a["context"]["answer"],"可以，但先不要执行")

    def test_complex_feedback_is_only_advisory(self):
        def evaluate(body):
            self.assertFalse({"approve","select"} & {c["candidate_id"] for c in body["choices"]})
            return suggestion(body) | dict(candidate_id="feedback", answer=dict(type="choice", choice="feedback"))
        self.evaluate.side_effect = evaluate
        actor = dict(workspace=self.context["workspace"], agent=os.environ["MULTICA_AGENT_ID"],
                     project=self.project, issue=self.context["issue"], task=str(uuid4()))
        pair = dict(self.context, actor=actor, project=self.project, kind="feedback", question="试听如何？",
                    answer="声音挺舒服，尤其开头那句。", intent="unclear")
        with patch.object(reply.client,"native_identity",return_value=(actor["task"],"fixture")), patch.object(
                reply.client,"request",return_value=pair) as req:
            def read():
                return reply.classify("feedback", pair["answer_id"])
            result = read()
            self.assertEqual((result["intent"], result["source"]), ("feedback","advisory"))
            self.assertFalse(result["execution_authorized"])
            edited = dict(pair,answer_revision=2)
            req.side_effect = [pair,dict(pair, intent="revoke"),edited,edited]
            self.assertEqual(read()["intent"],"unknown")
            self.assertEqual(read()["answer_revision"],2)
            self.assertEqual(self.evaluate.call_count,3)
            self.assertNotEqual(self.evaluate.call_args_list[1],self.evaluate.call_args_list[2])
            self.assertEqual(self.evaluate.call_args_list[0],self.evaluate.call_args_list[1])

    def test_denial_and_stale_result(self):
        for corruption in [dict(project_id=str(uuid4())),dict(input_digest="stale"),dict(candidate_id="approve"),
                           dict(parameters=dict(quota=99)),dict(disposition="abstain"),dict(status="unknown")]:
            self.evaluate.side_effect=lambda body:suggestion(body)|corruption
            self.assertEqual(self.call(),"unknown")
        for error in (s.DecisionServiceError("forbidden_scope"), TimeoutError()):
            self.evaluate.side_effect=error
            self.assertEqual(self.call(),"unknown")

    def test_no_disclosure(self):
        self.assertEqual(self.call("Bearer sensitive"),"unknown")
        with patch.dict(os.environ,MULTICA_WORKSPACE_ID=str(uuid4())):
            self.assertEqual(self.call(),"unknown")
        with patch.dict(os.environ,DECISION_AGENT_TOKEN=""):
            self.assertEqual(self.call(),"unknown")
        self.config.read_bytes.return_value='{"service":"https://example.org"}'
        self.assertEqual(self.call(),"unknown")
        self.evaluate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
