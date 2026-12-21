"""Only synthetic actors, authority objects and local fixtures."""
from datetime import datetime, timezone
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import Mock, patch
from types import SimpleNamespace
from uuid import NAMESPACE_URL, uuid5

import first_cast as fc
import first_guard
import first_readiness as ready
import first_release
import test_voice_sources
from first_episode import canonical, digest
from test_first_episode import uid


class ReadinessTests(TestCase):
    def test_source_inventory_has_no_attachment_fetch(self):
        f = test_voice_sources.SourceTest()
        f.setUp()
        audit = ready.voice_sources.audit
        fetch = Mock(side_effect=AssertionError("unexpected attachment read"))
        def inspect(*args, **kwargs):
            return audit(*args, fetch=fetch, **kwargs)
        with patch.object(fc,"current_project"), patch.object(ready.voice_inputs.catalog,"mandate"), \
                patch.object(ready.voice_inputs.catalog,"readback",return_value=f.doc), \
                patch.object(ready.voice_sources,"policy",return_value=f.rule), \
                patch.object(ready.voice_sources,"audit",side_effect=inspect), \
                patch.object(ready.voice_inputs,"confirmed",
                             return_value=({"sha256":ready.intake.APPROVAL},range(f.spec["roles"]))):
            self.assertEqual(ready.source_index(f.spec,f.read)["metadata_sources"],13)
        fetch.assert_not_called()

    def test_partial_observations_are_not_authority(self):
        spec = first_release.baseline()
        with patch.object(first_guard,"recording_inventory",return_value={"claim":0}), \
                patch.object(first_guard,"freeze_events",side_effect=OSError), \
                patch.object(ready,"projection",side_effect=OSError), \
                patch.object(ready,"material",side_effect=ValueError("private input")):
            result = ready.inspect(spec,Path("."),Mock(side_effect=OSError("network")))
        self.assertEqual(result["guard"],{"claim":0})
        self.assertEqual(result["candidate"],dict(status="unconfirmed",error="ValueError"))
        self.assertEqual(result["schedule"]["status"],"unconfirmed")
        self.assertNotIn("private input",str(result))
        self.assertFalse(result["execution_permitted"])
        self.assertEqual(result["live_balance"],"unknown")

    def test_current_signal_takes_priority_over_prior_report(self):
        view=dict(freeze="existing_receipt_matched",before_cutoff=True)
        self.assertEqual(ready.next_actions(view)[0],"reconcile_original_freeze")
        view["events"]=dict(pending=[])
        self.assertEqual(ready.next_actions(view)[0],"reuse_existing_freeze_receipt")
        view["events"]["pending"].append(dict(seq=1))
        self.assertEqual(ready.next_actions(view)[0],"hold_for_origin_review")
        view["events"]["pending"].append(dict(seq=2,explicit_stop=True))
        self.assertEqual(ready.next_actions(view)[0],"stop_affected_action_and_reconcile")
        self.assertEqual(ready.next_actions(dict(view,before_cutoff=False))[0],"stop_new_work")

    def test_dispatch_pins_scope_and_retry_without_exposing_input(self):
        freeze="1"*64
        spec=dict(workspace_id=uid(1),project_id=uid(2),issue_id=uid(3),writer=uid(4),
                  grant_id=uid(5),freeze=dict(sha256=freeze),enabled=True)
        slot="T001_000_025"
        ticket=dict(workspace_id=uid(1),project_id=uid(2),issue_id=uid(3),slot_id=slot,
                    grant_id=uid(5),freeze_sha256=freeze,seed=123,units=25,
                    registration_id=fc.registration_id(uid(3),freeze,slot,0))
        spec["dispatch_pins"]={slot:fc.slot_pin(ticket)}
        coords=fc.dispatch_fields(spec,slot,0,uid(6),uid(7),ticket=ticket)
        self.assertFalse({"seed","units"} & coords.keys())
        self.assertNotEqual(coords["registration_id"],fc.dispatch_fields(spec,slot,1,uid(6))["registration_id"])
        for change in (dict(seed=124),dict(grant_id=uid(9)),dict(registration_id=uid(8))):
            with self.assertRaises(ValueError):
                fc.dispatch_fields(spec,slot,0,uid(6),ticket=dict(ticket,**change))
        for change in (dict(dispatch_pins={}),dict(enabled=False)):
            with self.assertRaises(ValueError):
                fc.dispatch_fields(dict(spec,**change),slot,0,uid(6))

    def test_only_original_question_answer_pairs(self):
        spec = dict(freeze_issue=uid(1),lead=uid(2),catalog_writer=uid(3))
        common = dict(revision=1,issue_id=uid(1))
        q = dict(common,id=uid(4),parent_id=None,author_id=uid(2),author_type="agent",content="q")
        a = dict(common,id=uid(5),parent_id=uid(4),author_id=uid(3),author_type="member",content="yes")
        refs = q["id"],digest(b"q"),a["id"],digest(b"yes")
        def read(*args):
            return [dict(q,reply_count=1)] if "--roots-only" in args else [q,a]
        self.assertEqual(ready.decision(spec,read,refs),"original_matched")
        for change in (dict(parent_id=None),dict(content="no"),dict(author_id=uid(1)),
                       dict(revision=2),dict(revoked=True)):
            with patch.dict(a,change),self.assertRaises(ValueError):
                ready.decision(spec,read,refs)

    def test_pilots_fit_but_whole_turn_and_base_block(self):
        spec=dict(count=2, pilot_turns=["P001"], required_base=["A"], enabled=False)
        parts=[(dict(id=str(i),turn=f"{i:03}",sha256=str(i)*64),None) for i in (1,2)]
        turns=[dict(slot=s["id"],text_sha256=s["sha256"],status="ready",max_calls=1) for s,_ in parts]
        turns[1].update(status="resource_limit",split_proposal_only=[{},{}])
        report=dict(execution_permitted=False,roles={"A":dict(turns=turns)})
        record=dict(contract=dict(speaker="A"),execution_permitted=False,approval_snapshot=dict(approved=False))
        def run():
            return ready.coverage(spec,report,{"A":parts},{"A":record})
        result=run()
        self.assertEqual(result["pilot_budget_fit"],1)
        self.assertEqual(result["blocked"],["P002"])
        self.assertEqual(result["roles"]["A"]["input"],"base_draft")
        self.assertFalse(result["execution_permitted"])
        with patch.dict(record["approval_snapshot"],approved=True), self.assertRaises(ValueError):
            run()
        turns.reverse()
        with self.assertRaises(ValueError):
            run()

    def test_history_only_by_real_owner_and_project(self):
        spec = dict(writer=uid(1),project_id=uid(2),workspace_id=uid(3),issue_id=uid(4))
        row=dict(issue_id=ready.role_window.SCHEDULE, author_type="agent",author_id=uid(5),content="note")
        with patch.object(ready.role_window,"payload", return_value={"window":1}), \
                patch.object(ready.role_window,"owner_history") as history:
            history.side_effect=lambda read,s: ({s["owner_id"]:dict(issue_id=uid(4))},{})
            result=ready.schedule(spec,lambda *args:[row])
            self.assertEqual(result,dict(unreturned=2,target_unreturned=1,window_verified=False))
            with patch.dict(row,restricted=True),self.assertRaises(ValueError):
                ready.schedule(spec,lambda *args:[row])

    def test_operator_query_is_read_only(self):
        s=first_release.baseline()
        s.update(s["roles_binding"])
        with patch.object(first_guard,"_query",return_value={}) as query,patch.dict("os.environ",clear=True), \
                patch.object(first_guard.os,"name","posix"):
            first_guard.recording_inventory(s)
            sql=query.call_args.args[0]
            self.assertIn("BEGIN READ ONLY",sql)
            self.assertIn("ROLLBACK;",sql)
            self.assertIn(s["writer"],sql)
            with self.assertRaises(ValueError):
                first_guard.recording_inventory(dict(s,issue_id="wrong"))
            with patch.dict("os.environ",MULTICA_TASK_ID=uid(7)),self.assertRaises(ValueError):
                first_guard.recording_inventory(s)
            query.assert_called_once()

    def test_progress_gap_requires_live_matching_visible_records(self):
        root=ready.role_window.ROOT
        rows=[dict(id=root,revision=1,parent_id=None,content="schedule")]
        header=dict(id=root,reply_count=2,content_truncated=True)
        index=dict(total=3,progress=2,unsafe=0,visible_sha256=digest(
            (root+"::1:"+digest(b"schedule")).encode()))
        def read(*args):
            return [header] if "--roots-only" in args else rows
        with patch.object(ready,"schedule",return_value=dict(window_verified=False)), \
                patch.object(first_guard,"schedule_index",return_value=index):
            observation=ready.checked_schedule({},read)
            self.assertFalse(observation["window_verified"])
            for change in (dict(unsafe=1),dict(progress=1),dict(total=4)):
                with patch.dict(index,change),self.assertRaises(ValueError):
                    ready.checked_schedule({},read)
            with patch.dict(rows[0],content="replacement"),self.assertRaises(ValueError):
                ready.checked_schedule({},read)


class NativeChecks(TestCase):
    def setUp(self):
        self.guard=g=Mock()
        self.enterContext(patch.dict(sys.modules,guard_writer=g))
        self.actor=dict(task=uid(1),agent=uid(2),workspace=uid(3),project=uid(4),issue=uid(5))
        self.spec=dict(enabled=True,writer=uid(2),workspace_id=uid(3),project_id=uid(4),issue_id=uid(5),
                       limits=dict(fc.first_quota.LIMITS),
                       valid_from="2000-01-01T00:00:00Z",valid_until="2100-01-01T00:00:00Z")
        self.enterContext(patch.object(fc,"installed",return_value=self.spec))
        self.project=self.enterContext(patch.object(fc,"current_project",return_value=dict(
            status="in_progress",assignee_type="agent",assignee_id=uid(2),blocked_count=0)))
        g.resolve.return_value=(self.actor,"fixture",[])
        g.operation.side_effect=lambda action,s,p:str(uuid5(NAMESPACE_URL,str([action,s,p])))
        self.slots=["T001_000_001","T003_000_003"]
        self.items={s:self.item(s) for s in self.slots}

    def item(self,slot):
        c=dict(issue_id=uid(5),project_id=uid(4),workspace_id=uid(3),grant_id=uid(6),
               operation_id=slot+"/op",resource=slot,version="a"*64)
        plan={"recording.claim":[c],"recording.produce":[dict(c,version="b"*64)],
              "projected":dict(first=1,rework=0,claims=1,calls=1,gpu_seconds=180)}
        return SimpleNamespace(spec=self.spec,profile=dict(pilot_slots=self.slots),read=Mock(),
                   recording_action="recording.produce",execution=dict(run_id=uid(1)),slot=slot,live=Mock(),
                   ensure_ready=Mock(),claim_subject=Mock(return_value=c),plan=Mock(return_value=plan),
                   clock=lambda:datetime(2026,12,1,tzinfo=timezone.utc))

    def test_two_lists_reuse_only_original_pilots(self):
        def prepare():
            with patch.object(fc,"EpisodeCast",side_effect=lambda issue,s:self.items[s]):
                return fc.pilot_plan(uid(5),self.slots[0],uid(1))
        result=prepare()
        self.assertEqual(result,prepare())
        self.assertFalse(result["execution_permitted"])
        self.assertEqual(len(set(result["candidates"].values())),2)
        self.assertEqual(result["projected_demand"]["gpu_seconds"],360)
        with patch.dict(self.spec["limits"],gpu_seconds=359),self.assertRaisesRegex(ValueError,"estimate"):
            prepare()
        with patch.dict(self.items[self.slots[1]].plan.return_value["projected"],first=2),self.assertRaisesRegex(ValueError,"quota changed"):
            prepare()
        for subjects in result["subjects"].values():
            self.assertEqual([s["resource"] for s in subjects],self.slots)
        with patch.dict(self.actor,agent=uid(7)),self.assertRaises(ValueError):
            prepare()
        with patch.dict(self.project.return_value,status="backlog"),self.assertRaises(ValueError):
            prepare()
        other=self.items[self.slots[1]].plan.return_value["recording.produce"][0]
        with patch.dict(other,resource=self.slots[0]),self.assertRaises(ValueError):
            prepare()
        self.items[self.slots[1]].plan.side_effect=ValueError("spent")
        with self.assertRaises(ValueError):
            prepare()
        self.guard.request.assert_not_called()

    def test_preflight_never_writes_and_propagates_failures(self):
        obj=self.items[self.slots[0]]
        with patch.object(fc,"check_pair") as pair,patch.object(fc.first_quota,"reserve") as reserve:
            r=fc.EpisodeCast.preflight(obj)
            self.assertFalse(r["reserved"] or r["execution_permitted"])
            pair.assert_called_once()
            self.assertEqual(obj.ensure_ready.call_count,2)
            pair.side_effect=ValueError("no generation approval")
            with self.assertRaisesRegex(ValueError,"generation"):
                fc.EpisodeCast.preflight(obj)
            for failure in ("pending", "wrong writer", "window closed"):
                obj.live.side_effect=ValueError(failure)
                with self.assertRaisesRegex(ValueError,failure):
                    fc.EpisodeCast.preflight(obj)
            reserve.assert_not_called()
            self.guard.authorize.assert_not_called()
