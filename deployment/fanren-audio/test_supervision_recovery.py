"""Acceptance tests for the service boundary. No actual process or spend."""
from functools import partial
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import first_bridge
import first_cast as fc
import first_supervision as s
import test_first_supervision as fixture


class InterruptedStart(TestCase):
    def setUp(self):
        f = self.f = fixture.Supervision()
        f.setUp()
        self.addCleanup(f.doCleanups)
        provider = SimpleNamespace(reserve_start=partial(s.reserve_start, f.db),
                                   readback=partial(s.readback, f.db))
        self.enterContext(patch.object(first_bridge, "SCHEDULER", SimpleNamespace(supervision=provider)))
        self.state = {}
        def transition(key,phase):
            self.state.update(key=key,phase=phase)
            return dict(self.state)
        provider.ledger_transition = transition
        provider.ledger_readback = lambda k:dict(self.state)
        provider.ledger_preview = lambda identity:dict(identity=identity,pending=bool(self.state),
            projected=dict(claims=1,calls=1,first=1,rework=0,gpu_seconds=180))
        self.spend = Mock(side_effect=lambda a,b,c,debit,**kwargs:debit())
        op=fixture.uid()
        self.enterContext(patch.dict(sys.modules, guard_writer=SimpleNamespace(
            _execute=self.spend,operation=lambda *_:op)))
        from datetime import datetime, timezone
        self.start = provider.launch = Mock(side_effect=TimeoutError("lost launch response"))
        self.ticket = dict(f.key,window={"starts_at":"2026-12-20T00:00:00+00:00","ends_at":"2026-12-20T00:20:00+00:00"})
        item = self.item = object.__new__(fc.EpisodeCast)
        item.spec = dict(issue_id=s.FIRST_ISSUE, writer=f.key["owner_id"],
                         project_id=fixture.uid(), limits=fc.first_quota.LIMITS)
        item.recording_action=fc.first_quota.PRODUCE
        item.live=Mock()
        item.binding = {k:f.key[k] for k in ("issue_id","slot_id","registration_id")}
        item.execution = {k:f.key[k] for k in ("window_id","run_id")}
        item.clock=lambda:datetime(2026,12,20,tzinfo=timezone.utc)
        item.entry = "fixture"
        item.command = Mock(return_value=["synthetic"])
        item.pending_path = lambda: f.path.parent/"pending.json"
        item.claim_subject = lambda: dict(test=True)
        item.check_slot = Mock()
        item._generation = {}

    def check_unsettled(self):
        f = self.f
        with self.assertRaises(ValueError):
            self.item.launch_job(None, None, self.ticket, None, None, None)
        with self.assertRaises(ValueError):
            self.item.protected("recording.claim", None)
        self.spend.assert_called_once()
        self.assertIn(self.state["phase"],("preparing","debited"))
        self.assertFalse(self.item.pending_path().exists())
        other = f.connect()
        self.assertEqual(s.readback(other, f.key), dict(branch="start", pending=True))
        for action in (s.reserve_start, s.seal):
            with self.assertRaises(ValueError):
                action(other, f.key)

    def test_claim_denied_after_reservation(self):
        self.spend.side_effect = PermissionError("denied")
        with self.assertRaises(PermissionError):
            self.item.protected("recording.claim", None)
        self.check_unsettled()
        self.assertEqual(self.state["phase"],"preparing")
        self.start.assert_not_called()

    def test_lost_launch_response(self):
        self.item.protected("recording.claim", lambda:None)
        self.assertEqual(self.state["phase"],"debited")
        with self.assertRaises(TimeoutError):
            self.item.launch_job(None, None, self.ticket, None, None, None)
        self.check_unsettled()
        self.start.assert_called_once_with(self.f.key)
        self.item.command.assert_not_called()
