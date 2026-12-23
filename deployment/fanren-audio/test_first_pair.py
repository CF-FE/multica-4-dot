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
    def test_t001_requires_both_reviewed_subjects_before_reservation(self):
        from types import ModuleType
        import first_release
        guard=ModuleType("client")
        guard.__file__=__file__
        exec(compile(first_release.recording_client(),"guard_writer.py","exec"),vars(guard))
        claim=dict(workspace_id="e25be43b-82b6-419d-9085-bb5c5700b1af",
                   project_id="be3d81b3-9bbd-4b58-98f6-6180911cea96",
                   issue_id="01a29102-9ef6-7976-830f-79c2f0d475af",
                   grant_id="01a2918a-9da3-7108-a738-62455f384c02",
                   operation_id="8de1d7bf-e68c-50f0-a4c6-b01f7c79b41f/T001_000_089/generate_voice_clone/1",
                   resource="T001_000_089",
                   version="6aa647bd4a5ea2868f2fb057d8ff8ac0c6e63647d9e8cb5d0df633f689ec54d7")
        generate=dict(claim,version="c6adfe38d72f70ab3e20083d8a6a62ba5481a141a1ab463576976ba20330a003")
        pair._check_candidates(guard,claim["project_id"],claim,generate)
        for subject in (claim,generate):
            with self.subTest(version=subject["version"]),self.assertRaises(ValueError):
                pair._check_candidates(guard,claim["project_id"],
                    dict(claim,version="0"*64) if subject is claim else claim,
                    dict(generate,version="0"*64) if subject is generate else generate)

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
        guard=Mock()
        guard.operation.return_value=uid()
        indexed=pair.pilot_index(spec,{slot:ticket},guard=guard)
        self.assertEqual(indexed["pilots"][0]["claim_execution"],guard.operation.return_value)
        self.assertEqual(guard.operation.call_args.args[0],"recording.claim")
        guard.request.assert_not_called()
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
        for r in rules.values():
            r["candidate"]=pair.sha256(pair.canonical(r["executions"])).hexdigest()
            r["max_uses"]=1
            r["review_ref"]["revision"]=1
        self.g = Mock()
        self.g.operation.side_effect = lambda op,*args: rules[op]["executions"][0]
        self.g.resolve.side_effect = lambda op:(a,"secret",[rules[op]])
        self.receipt = {}
        def read(_,req):
            self.assertIn(req["mode"],("receipt","route_check"))
            r, = [r for r in rules.values() if r["id"]==req["scope"]]
            k=r["action"]
            if req["mode"]=="receipt":
                return dict(req,action=k,decision=r["decision_id"],**self.receipt.get(k,dict(status="not_registered",remaining=1)))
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

    def prepare_ticket(self,retry=0):
        item=self.item
        b=item.binding
        b.update(episode="09-01",directory="test",text_version="v1",source_sha256="d"*64,
                 freeze_sha256="a"*64,text_sha256="e"*64,character_id="C1",seed=1,units=2,scope_id="b"*64)
        item.retry=retry
        item.recording_action="recording.rework" if retry else "recording.produce"
        b["registration_id"]=pair.first_cast.registration_id(b["issue_id"],b["freeze_sha256"],item.slot,retry)
        item.spec.update(enabled=True,freeze={"sha256":b["freeze_sha256"]})
        self.claim=pair.claim_only(b)
        self.generate=dict(self.claim,version="d"*64)
        item.execution.update(window_id=uid(),dispatch_id=uid())
        item.live.return_value=dict(b,**item.execution,verified_at=item.clock().isoformat(),
            owner_id=item.spec["writer"],window=dict(id=item.execution["window_id"],resource="win-work/GPU0",
                issue_id=b["issue_id"],slot_id=item.slot,run_id=item.execution["run_id"],
                starts_at=item.clock().isoformat(),ends_at="2026-02-01T00:05:00Z"))
        for op,r in self.rules.items():
            r["candidate"]=pair.sha256(pair.canonical(r["executions"])).hexdigest()
            r["max_uses"]=1
            r["review_ref"]["revision"]=1
            self.receipt[op]=dict(status="not_registered",remaining=1)

    def test_spent_scope_does_not_hide_other_action(self):
        self.prepare_ticket()
        self.receipt["recording.claim"]["remaining"]=0
        self.receipt["recording.produce"]["status"]="pending"
        records=self.check()["records"]
        self.assertEqual(records["recording.claim"]["status"],"insufficient_unreserved_uses")
        self.assertEqual(records["recording.produce"]["status"],"reconcile")

    def test_stop_during_route_reads(self):
        self.prepare_ticket()
        self.item.live.side_effect=[self.item.live.return_value,ValueError("late stop")]
        with self.assertRaisesRegex(ValueError,"late stop"):
            pair.require_subjects(self.item,self.g,self.claim,self.generate)
        self.assertEqual(self.g.request.call_count,4)

    def test_required_pair_success(self):
        for retry in (0,1,2):
            self.prepare_ticket(retry)
            self.assertIsNone(pair.require_pair(self.item,self.g))
        self.assertEqual(self.item.live.call_count,9)
        self.assertEqual(self.g.request.call_count,12)

    def test_required_pair_fails_closed(self):
        from unittest.mock import patch
        self.prepare_ticket()
        for op in ("recording.claim","recording.produce"):
            for change in (dict(status="pending"),dict(status="retired"),dict(status="unknown"),
                           dict(remaining=0),dict(used="stamp"),dict(issued="stamp")):
                with patch.dict(self.receipt[op],change),self.assertRaises(ValueError):
                    pair.require_pair(self.item,self.g)
            for change in (dict(review_ref=None),dict(candidate="a"*64)):
                with patch.dict(self.rules[op],change),self.assertRaises(ValueError):
                    pair.require_pair(self.item,self.g)
        with patch.object(self.item,"retry",1),self.assertRaises(ValueError):
            pair.require_pair(self.item,self.g)
        with patch.dict(self.actor,task=uid()),self.assertRaises(ValueError):
            pair.require_pair(self.item,self.g)
        with patch.object(self.g.resolve,"side_effect",lambda op:(self.actor,"secret",[self.rules[op]]*2)),self.assertRaises(ValueError):
            pair.require_pair(self.item,self.g)
        ticket=self.item.live.return_value
        self.item.live.side_effect=[ticket,dict(ticket,window=dict(ticket["window"],ends_at="2026-02-01T00:01:00Z"))]
        with self.assertRaises(ValueError):
            pair.require_pair(self.item,self.g)

    def test_other_occupant_blocks_before_claim(self):
        self.prepare_ticket()
        r=self.rules["recording.produce"]
        sibling=uid()
        target=r["executions"][0]
        r["executions"]=sorted([sibling,target])
        r["candidate"]=pair.sha256(pair.canonical(r["executions"])).hexdigest()
        self.g.operation.side_effect=lambda op,*args:target if op=="recording.produce" else self.rules[op]["executions"][0]
        original=self.g.request.side_effect
        def receipt(token,req):
            result=original(token,req)
            if req["execution"]==sibling:
                result.update(status="pending",issued="stamp")
            return result
        self.g.request.side_effect=receipt
        self.assertEqual(self.check()["records"]["recording.produce"]["status"],"insufficient_unreserved_uses")
        with self.assertRaisesRegex(ValueError,"insufficient_unreserved_uses"):
            pair.require_pair(self.item,self.g)
        self.g.request.side_effect=original
        self.assertIsNone(pair.require_pair(self.item,self.g))

    def test_recheck_uses_actual_generation_after_claim_prepared(self):
        self.prepare_ticket()
        rule=self.rules["recording.produce"]
        target=rule["executions"][0]
        sibling=uid()
        rule["executions"]=sorted([target,sibling])
        rule["candidate"]=pair.sha256(pair.canonical(rule["executions"])).hexdigest()
        self.g.operation.side_effect=lambda op,*args:target if op=="recording.produce" else self.rules[op]["executions"][0]
        pair.require_pair(self.item,self.g)
        self.item.plan=Mock(side_effect=AssertionError("no replanning"))
        self.item.ensure_ready.side_effect=AssertionError("claim pending is expected")
        self.receipt["recording.claim"]=dict(status="pending",issued="now",remaining=1)
        self.g.resolve.reset_mock()
        pair.require_subjects(self.item,self.g,self.claim,self.generate,claim_prepared=True)
        self.g.resolve.assert_called_once_with("recording.produce")
        original=self.g.request.side_effect
        def occupied(token,req):
            result=original(token,req)
            if req["execution"]==sibling:
                result.update(status="pending",issued="now")
            return result
        self.g.request.side_effect=occupied
        with self.assertRaisesRegex(ValueError,"insufficient_unreserved_uses"):
            pair.require_subjects(self.item,self.g,self.claim,self.generate,claim_prepared=True)
        with self.assertRaisesRegex(ValueError,"reconcile"):
            pair.require_subjects(self.item,self.g,self.claim,self.generate)
        self.item.plan.assert_not_called()

    def test_prepared_phase_keeps_identity_and_exact_claim(self):
        self.prepare_ticket(1)
        def require(claim,generate):
            pair.require_subjects(self.item,self.g,claim,generate,claim_prepared=True)
        with self.assertRaises(ValueError):
            require(dict(self.claim,version="a"*64),self.generate)
        with self.assertRaises(ValueError):
            require(self.claim,dict(self.generate,grant_id=uid()))
        self.actor["task"]=uid()
        with self.assertRaises(ValueError):
            require(self.claim,self.generate)
