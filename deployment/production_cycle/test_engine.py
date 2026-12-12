import json
import sqlite3
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from uuid import uuid4

import engine
import entry
from production_cycle import fanren
from production_cycle.engine import Conflict as ScopedConflict


class Engine(unittest.TestCase):
    def test_unknown_or_consumed_is_terminal_for_this_call(self):
        for status in ("reconcile", "claimed", "delivered", "complete", "terminal_rejected"):
            adapter = Mock(source="s")
            adapter.lookup.return_value = {"status": status}
            self.assertEqual(engine.dispatch_once(adapter)["status"], status)
            adapter.authorize.assert_not_called()
            adapter.submit.assert_not_called()

    def test_unbound_and_exhausted_are_not_reserved(self):
        for source, proof, budget in (("other", "p", 1), ("s", None, 1),
                                      ("s", "p", False), ("s", "p", 0)):
            adapter = Mock(source="s")
            adapter.lookup.return_value = None
            adapter.authorize.return_value = engine.Permit(source, proof, budget, {})
            with self.assertRaises(engine.Conflict):
                engine.dispatch_once(adapter)
            adapter.reserve.assert_not_called()

    def test_cas_loser_and_missing_proposal_do_not_send(self):
        for method in ("authorize", "reserve"):
            a = Mock(source="s")
            a.lookup.return_value = None
            a.authorize.return_value = engine.Permit("s", "p", 1, {})
            getattr(a, method).return_value = engine.Hold({"status": "wait"})
            self.assertEqual(engine.dispatch_once(a), {"status": "wait"})
            a.submit.assert_not_called()

    def test_ack_loss_reads_only(self):
        a = Mock(source="s")
        a.lookup.side_effect = [None, {"status":"complete"}]
        a.authorize.return_value = engine.Permit("s","p",1,{})
        a.submit.side_effect = TimeoutError()
        a.receipt.return_value = {"status":"reconcile"}
        for expected in ("reconcile", "complete"):
            self.assertEqual(engine.dispatch_once(a)["status"],expected)
        a.submit.assert_called_once()
        a.receipt.assert_called_once()

    def test_routes_scoped_and_unambiguous(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE fanren_outcome_units(id,snapshot)")
        policy = dict(workspace_id="w",project_id="p")
        reg = str(uuid4())
        self.assertIsNone(entry.route(db, reg, policy))
        for delta, mode in [({}, "audio"), ({"scene":"cover.internal_review"}, "cover"),
                            ({"project_id":"other"},None), ({"workspace_id":"other"},None),
                            ({"scene":"video"},None), ({"sample_kind":"fixture"},None)]:
            snapshot = dict(policy, scene="audio.targeted-rework",sample_kind="natural")
            snapshot.update(delta)
            db.execute("DELETE FROM fanren_outcome_units")
            db.execute("INSERT INTO fanren_outcome_units VALUES (?,?)",(reg,json.dumps(snapshot)))
            self.assertEqual(entry.route(db, reg, policy),mode)
        snapshot = dict(policy, scene="audio.targeted-rework", sample_kind="natural", task_id="i", unit_id="u")
        db.execute("UPDATE fanren_outcome_units SET snapshot=?", (json.dumps(snapshot),))
        for child in ("c","d"):
            db.execute("INSERT INTO fanren_outcome_units VALUES (?,?)",
                       (child,json.dumps(dict(snapshot, prior_registration_id=reg))))
            if child=="c":
                self.assertEqual(fanren.successor_id(db,reg),child)
                db.execute("UPDATE fanren_outcome_units SET snapshot=json_set(snapshot,'$.project_id','other') WHERE id='c'")
                with self.assertRaises(ScopedConflict):
                    fanren.successor_id(db,reg)
        with self.assertRaises(ScopedConflict):
            fanren.successor_id(db,reg)

    def test_owner_and_thread(self):
        issue = dict(project_id="p",status="in_progress")
        run = dict(id="r",issue_id="i",agent_id="a",status="running",trigger_comment_id="t")
        h = SimpleNamespace(issue="i",site=SimpleNamespace(project_id="p"),agent="a",run="r",
                            native=lambda _, op, *args: issue if op=="get" else [run],
                            thread=SimpleNamespace(comments={"t":{"id":"t"}},in_scope=lambda row:True))
        self.assertEqual(engine.original_parent(h),"t")
        for obj,key in [(issue,"project_id"), (run,"issue_id"), (run,"agent_id"),
                        (run,"status"),(run,"trigger_comment_id")]:
            old = obj[key]
            obj[key]="other"
            with self.assertRaises(engine.Conflict):
                engine.original_parent(h)
            obj[key]=old

    def test_observation_must_be_current_and_exact(self):
        ref = dict(registration_id="r",revision=1)
        row = dict(reference=ref, current=True, observation=dict(outcome="not_met"))
        self.assertTrue(engine.current_failure(row,ref,"r"))
        self.assertFalse(engine.current_failure(row,ref,"other"))
        self.assertFalse(engine.current_failure(row,dict(ref,revision=2),"r"))
        self.assertFalse(engine.current_failure(dict(row,current=False),ref,"r"))
