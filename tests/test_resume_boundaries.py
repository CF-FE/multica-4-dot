"""Never call a real host or interface from this test."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from decision_loop import resume, reply


class Boundaries(TestCase):
    def setUp(self):
        self.rt = SimpleNamespace(context=SimpleNamespace(agent_id="agent",run_id="task"),
                                  checkpoint=SimpleNamespace(workspace_id="ws",project_id="p",issue_id="i"))
        self.client=Mock()
        self.recheck=Mock()
        self.execution=str(uuid4())
        self.plan=dict(intent=self.execution,scope="native_"+"a"*32,candidate="a"*64,purpose="internal",
                       review=str(uuid4()),review_sha="f"*64)
        self.actor=dict(workspace="ws",project="p",issue="i",agent="agent",task="task")
        self.rule=dict(id=self.plan["scope"],executions=[self.execution],adapter="external_effect",
                       candidate=self.plan["candidate"],purpose="internal",
                       review_ref=dict(id=self.plan["review"],sha=self.plan["review_sha"],revision=1))
        self.client.resolve.return_value=(self.actor,"synthetic",[self.rule])

    def test_unknown_inflight_and_unverified_effect_never_repeat(self):
        for action in reply.ACTIONS:
            self.plan["action"]=self.rule["action"]=action
            module="decision_loop.sample" if action=="sample.adopt" else "decision_loop.writers"
            with patch(module+".execute") as write,patch(module+".reconcile",return_value=None):
                for status in ("unknown","unconsumed","committed","writer_returned"):
                    self.client.request.return_value=dict(scope=self.plan["scope"],decision=self.plan["scope"],
                        action=action,execution=self.execution,status=status,refs=[self.plan["review"]])
                    outcome,proof=resume.execute_once(self.rt,self.client,self.plan,{},self.recheck)
                    self.assertIsNone(proof)
                    self.assertNotEqual(outcome,"completed")
                write.assert_not_called()

    def test_freeze_recheck_preserves_bound_writer_checks(self):
        self.plan["action"]=self.rule["action"]="artifact.freeze"
        self.client.operation.return_value=self.execution
        guard=resume.BoundWriter(self.rt,self.client,self.plan,self.recheck)
        route=Mock()
        guard.run_attested("artifact.freeze",{},Mock(),recheck=route)
        call=self.client._execute.call_args.kwargs
        self.assertTrue(call["attested"])
        for phase in ("prepare","consume"):
            call["recheck"](self.rule,self.execution)
        self.assertEqual(self.recheck.call_count,2)
        self.assertEqual(route.call_count,2)
        with self.assertRaises(PermissionError):
            call["recheck"](self.rule|dict(id="other"),self.execution)
        self.assertEqual(route.call_count,2)
        route.side_effect=PermissionError("wrong parent")
        with self.assertRaisesRegex(PermissionError,"wrong parent"):
            call["recheck"](self.rule,self.execution)

    def test_wrong_review_scope_and_changed_condition(self):
        for name in reply.ACTIONS:
            self.plan["action"]=self.rule["action"]=name
            guard=resume.BoundWriter(self.rt,self.client,self.plan,self.recheck)
            for change in (dict(id="other"),dict(review_ref={}),dict(action="media.publish"),
                           dict(candidate="wrong"),dict(purpose="different")):
                with self.assertRaises(PermissionError):
                    guard.check(self.rule|change,self.execution)
            self.recheck.side_effect=ValueError("changed")
            with self.assertRaises(ValueError):
                guard.check(self.rule,self.execution)
            with patch.dict(self.actor,agent="someone else"), self.assertRaises(PermissionError):
                guard.resolve(name)
