"""Synthetic supervisor only. No production paths, Job, Guard or GPU."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest import TestCase
from uuid import uuid4

import first_supervision as s


def uid():
    return str(uuid4())


class Supervision(TestCase):
    def connect(self):
        db = sqlite3.connect(self.path)
        self.addCleanup(db.close)
        return db

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "fixture.sqlite"
        self.db = self.connect()
        self.db.execute(s.SCHEMA)
        self.key = dict(resource=s.RESOURCE, issue_id=s.FIRST_ISSUE, run_id=uid(), slot_id="T001_000_023",
                        window_id=uid(), registration_id=uid(), owner_id=uid())
        self.common = dict(identity=self.key, pending=False, supervisor_final=True, processes_after=0)

    def stopped(self, key, branch):
        self.assertEqual(branch, "sealed")
        self.assertEqual(s.readback(self.connect(), key), dict(branch="sealed",pending=True))
        return dict(self.common, process_created=False, generation_calls=0)

    def job(self):
        key = self.key
        source = dict(id=key["slot_id"])
        action = f'{key["registration_id"]}/{source["id"]}/generate_custom_voice/1'
        ticket = dict(key,window=dict(resource=key["resource"],id=key["window_id"],
                          **{k:key[k] for k in ("issue_id","slot_id","run_id")}))
        req = s.canonical(dict(authority=ticket,issue_id=key["issue_id"], source_slot=source, api_action=action,
                               run_id=key["run_id"], session=2, max_generation_calls=1,
                               method="generate_custom_voice"))
        job = dict(label="qwen", finished_utc="2026-12-01T00:00:00Z", suspended_before_job_assignment=True,
                   samples=5, pid=42, stop_reason=None, observation_failures=[], actual_exit_code=0,
                   own_job_active_processes_after=0)
        run = dict(job=job, run_id=key["run_id"], api_action=action, request_sha256=s.digest(req),
                   mutex=dict(name=s.MUTEX, session_id=2, released=True, closed=True))
        return dict(self.common, attempt=dict(ticket=ticket,job_id=action), request=req, run=s.canonical(run),
                    verified_wav_sha256="a"*64, wave=dict(api_action=action,sha256="a"*64,readback="exact_pcm"),
                    **{"generate-begin":dict(api_action=action,count=1,phrase_slots=[source]),
                       "generate-return":dict(api_action=action,count=1,waveform_count=1,sample_rate=s.RATE)})

    def test_race_single_winner(self):
        barrier = Barrier(2)
        def contest(choose):
            db = sqlite3.connect(self.path)
            try:
                barrier.wait(timeout=5)
                choose(db, self.key)
                return 1
            except ValueError:
                return 0
            finally:
                db.close()
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(contest,[s.reserve_start, s.seal])), 1)
        self.assertTrue(s.readback(self.db,self.key)["pending"])

    def test_lost_ack(self):
        s.seal(self.db,self.key)
        with self.assertRaises(ValueError):
            s.reserve_start(self.connect(), self.key)
        first = s.finish(self.connect(), self.key, supervisor_read=self.stopped)
        self.assertEqual(s.readback(self.connect(),self.key),first)
        self.assertFalse(first["proof"]["job_started"])
        self.assertNotIn("guard_clear",first["proof"])
        with self.assertRaises(ValueError):
            s.finish(self.db,self.key,supervisor_read=self.stopped)
        for name in ("run_id","registration_id","owner_id","window_id"):
            with self.assertRaises(ValueError):
                s.readback(self.db,dict(self.key,**{name:uid()}))

    def test_no_absence_inference(self):
        with self.assertRaises(ValueError):
            s.finish(self.db,self.key,supervisor_read=self.stopped)
        s.seal(self.db,self.key)
        for change in [None,dict(pending=True),dict(process_created=True),dict(processes_after=1),
                       dict(job_started=True),dict(generation_calls=False),dict(supervisor_final=False)]:
            with self.assertRaises(ValueError):
                s.finish(self.db,self.key,supervisor_read=lambda *a: None if change is None
                         else {**self.stopped(*a),**change})
        self.assertTrue(s.readback(self.db,self.key)["pending"])

    def test_original_job_only(self):
        s.reserve_start(self.db,self.key)
        for choose in (s.seal,s.reserve_start):
            with self.assertRaises(ValueError):
                choose(self.db,self.key)
        for mutation in ("residual","calls","request","wav","attempt","owner","contradiction"):
            item = self.job()
            if mutation == "residual":
                run = s.load(item["run"])
                run["job"]["own_job_active_processes_after"]=1
                item["run"]=s.canonical(run)
            if mutation == "calls":
                item["generate-return"]["count"]=2
            if mutation == "request":
                item["request"]+=b" "
            if mutation == "wav":
                item["verified_wav_sha256"]="b"*64
            if mutation == "owner":
                item["attempt"]["ticket"]["owner_id"]=uid()
            if mutation == "contradiction":
                item["process_created"]=False
            if mutation == "attempt":
                item["attempt"]["ticket"]=dict(self.key,window_id=uid())
            with self.assertRaises(ValueError):
                s.finish(self.db,self.key,supervisor_read=lambda *a:item)
        item = self.job()
        s.finish(self.db,self.key,supervisor_read=lambda *a:item)
        proof = s.readback(self.connect(),self.key)["proof"]
        self.assertEqual(proof["terminal_sha256"],s.digest(item["run"]))
        self.assertEqual(proof["generation_calls"],1)
        self.assertNotIn("debit_confirmed",proof)

    def test_real_claim_and_launch_boundaries(self):
        from unittest.mock import Mock, patch
        from types import SimpleNamespace
        from functools import partial
        import first_cast as fc
        import first_bridge, sys
        item=object.__new__(fc.EpisodeCast)
        item.spec=dict(issue_id=s.FIRST_ISSUE,writer=self.key["owner_id"],project_id=uid(),limits=fc.first_quota.LIMITS)
        item.binding={k:self.key[k] for k in ("issue_id","slot_id","registration_id")}
        item.execution={k:self.key[k] for k in ("window_id","run_id")}
        item.entry="fixture"
        item.command=Mock(return_value=["no-real-process"])
        item.pending_path=lambda:self.path.parent/"pending.json"
        item.claim_subject=lambda:dict(test=True)
        item.check_slot=Mock()
        item.recording_action=fc.first_quota.PRODUCE
        item.live=Mock()
        item._generation={}
        from datetime import datetime, timezone
        item.clock=lambda:datetime(2026,12,20,tzinfo=timezone.utc)
        item.output="fixed"
        item.action_key=lambda:"fixture"
        ticket=dict(self.key,window={"starts_at":"2026-12-20T00:00:00+00:00","ends_at":"2026-12-20T00:20:00+00:00"})
        provider=SimpleNamespace(launch=Mock(return_value={"run_id":self.key["run_id"],"api_action":"fixture"}),
                                 reserve_start=partial(s.reserve_start,self.db),
                                 readback=partial(s.readback,self.db))
        bridge=SimpleNamespace(supervision=provider)
        launch=Mock()
        op=uid()
        spend=Mock(side_effect=lambda a,b,c,f,**kw:f())
        effect=Mock(return_value="ok")
        with patch.dict(sys.modules,guard_writer=SimpleNamespace(_execute=spend,operation=lambda *_:op)), \
                patch.object(first_bridge,"SCHEDULER",None):
            with self.assertRaisesRegex(ValueError,"provider"):
                item.protected("recording.claim",None)
            spend.assert_not_called()
            self.assertFalse(item.pending_path().exists())
            with patch.object(first_bridge,"SCHEDULER",bridge):
                projection=dict(claims=1,calls=1,first=1,rework=0,gpu_seconds=180)
                provider.ledger_preview=Mock(return_value=dict(identity=self.key,pending=False,projected=projection))
                with self.assertRaisesRegex(ValueError,"missing ledger provider"):
                    item.protected("recording.claim",effect)
                self.assertEqual(item.ensure_ready(),projection)
                state={}
                def transition(key,phase):
                    state.update(key=key,phase=phase)
                    return dict(state)
                provider.ledger_transition=Mock(side_effect=transition)
                provider.ledger_readback=Mock(side_effect=lambda k:dict(state))
                provider.ledger_preview.return_value["pending"]=True
                with self.assertRaisesRegex(ValueError,"reconcile"):
                    item.protected("recording.claim",effect)
                provider.ledger_preview.return_value["pending"]=False
                with patch.object(fc.first_quota,"reserve",side_effect=AssertionError), patch.object(
                        fc.managed_voice,"write_new",side_effect=AssertionError):
                    item.protected("recording.claim",effect)
                spend.assert_called_once()
                effect.assert_called_once()
                self.assertEqual([c.args[1] for c in provider.ledger_transition.call_args_list],["preparing","debited"])
                self.assertEqual(state["key"]["execution"],op)
                self.assertFalse(item.pending_path().exists())
                provider.ledger_readback.side_effect=lambda k:dict(state,phase="preparing")
                with self.assertRaisesRegex(ValueError,"unconfirmed"):
                    item._ledger_check(state["key"],"debited")
                self.assertEqual(provider.ledger_transition.call_count,2)
                provider.ledger_readback.side_effect=lambda k:dict(state)
                with self.assertRaises(ValueError):
                    s.seal(self.db,self.key)
                item.launch_job(None,launch,ticket,None,None,None)
                with self.assertRaises(ValueError):
                    item.launch_job(None,launch,ticket,None,None,None)
                launch.launch.assert_not_called()
                item.command.assert_not_called()
                provider.launch.assert_called_once_with(self.key)
                item.observed=Mock(return_value=dict(status="unclaimed"))
                with patch.object(fc.role_cast.Cast,"submit",return_value=dict(status="complete",run_id=self.key["run_id"])), patch("first_pair.require_pair"):
                    item.submit()
                    self.assertEqual(state["phase"],"complete")
                    with self.assertRaisesRegex(ValueError,"missing original debit"):
                        item.submit()
                    self.assertEqual(provider.ledger_transition.call_count,3)

    def test_lost_supervisor_ack_stops_before_claim(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        import first_bridge
        item=SimpleNamespace(binding=self.key,execution={},spec={"writer":self.key["owner_id"]})
        def lose(key):
            s.reserve_start(self.db,key)
            raise TimeoutError
        provider=SimpleNamespace(reserve_start=lose,readback=s.readback,launch=self.fail)
        with patch.object(first_bridge,"SCHEDULER",SimpleNamespace(supervision=provider)):
            with self.assertRaises(TimeoutError):
                s.claim_start(item)
            with self.assertRaises(ValueError):
                s.claim_start(item)
            self.assertTrue(s.readback(self.connect(),self.key)["pending"])
