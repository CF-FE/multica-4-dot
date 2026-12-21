"""No host, authorization service, private input or runtime calls."""
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

import first_pair as pair


def uid():
    return str(uuid4())


class ReadPair(TestCase):
    def test_pilot_index_is_keyed_by_input_not_a_generation_grant(self):
        original=self.item.binding
        slot="T001_000_080"
        ticket=dict(original,slot_id=slot,freeze_sha256="a"*64)
        for k in ("grant_id","registration_id"):
            del ticket[k]
        spec=dict(self.item.spec,pilot_turns=["P001"],freeze={"sha256":"a"*64},
                  dispatch_pins={slot:pair.first_cast.slot_pin(ticket)})
        output=pair.pilot_index(spec,{slot:ticket})
        self.assertFalse(output["execution_permitted"])
        self.assertEqual(output["generation"],"requires_live_plan")
        self.assertEqual(output,pair.pilot_index(spec,{slot:ticket}))
        self.assertNotIn("preset",str(output))
        with self.assertRaises(ValueError):
            pair.pilot_index(spec,{slot:dict(ticket,preset="changed")})
        with self.assertRaises(ValueError):
            pair.pilot_index(dict(spec,pilot_turns=["P001","P001"]),{slot:ticket})

    def setUp(self):
        a = self.actor = dict(task=uid(),issue=uid(),workspace=uid(),project=uid(),agent=uid())
        b = dict(slot_id="T019_083_175",registration_id=uid(),grant_id=uid(),maximum_attempts=1,
                 preset="base_fixed_reference",**{k+"_id":a[k] for k in ("workspace","project","issue")})
        s = dict(b,lead=uid(),writer=a["agent"],valid_from="2026-01-01T00:00:00Z",
                 valid_until="2027-01-01T00:00:00Z")
        self.claim = pair.claim_only(b)
        self.generate = dict(self.claim,version="b"*64)
        self.item = SimpleNamespace(spec=s,binding=b,slot=b["slot_id"],recording_action="recording.produce",
            execution=dict(run_id=a["task"]),live=Mock(),ensure_ready=Mock(),
            clock=lambda:datetime(2026,2,1,tzinfo=timezone.utc))
        self.item.plan = lambda: {"recording.claim":[self.claim],self.item.recording_action:[self.generate],
                                  "execution_permitted":False}
        rules = self.rules = {op:dict(a,action=op,id=uid(),decision_id=uid(),candidate="c"*64,
             purpose="internal",adapter="external_effect",executions=[uid()],review_ref=dict(id=uid(),sha="d"*64))
             for op in ("recording.claim","recording.produce","recording.rework")}
        self.g = Mock()
        self.g.operation.side_effect = lambda op,*args: rules[op]["executions"][0]
        self.g.resolve.side_effect = lambda op:(a,"secret",[rules[op]])
        self.receipt = {}
        def read(_,req):
            self.assertIn(req["mode"],("receipt","route_check"))
            r, = [r for r in rules.values() if r["id"]==req["scope"]]
            k=r["action"]
            if req["mode"]=="receipt":
                return dict(req,action=k,decision=r["decision_id"],**self.receipt.get(k,dict(status="not_registered")))
            return dict(req,status="eligible",actor=dict(a,specialist=a["agent"],lead=s["lead"]),
                        action=k,candidate=r["candidate"],purpose="internal",
                        review=r["review_ref"]["id"],review_sha=r["review_ref"]["sha"])
        self.g.request.side_effect = read

    def check(self):
        result=pair.inspect(self.item,self.g)
        self.assertFalse(result["execution_permitted"] or result["reserved"] or result["retry_permitted"])
        self.assertNotIn("secret",str(result))
        return result

    def test_pair_and_rework(self):
        for op in ("recording.produce","recording.rework"):
            self.item.recording_action=op
            self.assertEqual(self.check()["routes"],"observed_eligible")
        self.assertEqual(self.g.request.call_count,8)

    def test_pending_conflict_no_duplicate(self):
        self.receipt["recording.claim"]=dict(status="writer_returned",used="time")
        self.rules["recording.produce"]["review_ref"]=None
        result=self.check()["records"]
        self.assertEqual(result["recording.claim"]["status"],"reconcile")
        self.assertEqual(result["recording.produce"]["status"],"check_original_review")
        self.g.resolve.side_effect=lambda op:(self.actor,"secret",[] if op=="recording.claim" else [self.rules[op]]*2)
        result=self.check()["records"]
        self.assertEqual(result["recording.claim"]["status"],"check_original_question")
        self.assertEqual(result["recording.produce"]["status"],"ambiguous_binding")

    def test_no_foreign_plan_or_expired_window(self):
        self.generate["resource"]="wrong"
        with self.assertRaises(ValueError):
            self.check()
        self.item.live.side_effect=ValueError("expired")
        with self.assertRaisesRegex(ValueError,"expired"):
            self.check()
        self.g.request.assert_not_called()
