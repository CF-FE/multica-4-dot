"""Synthetic Base contract, real planning, no native Run, Guard calls or audio model."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import first_cast as fc
import first_direction as direction
import first_episode as fe
import managed_voice as mv
import test_first_reference as mixed


class SegmentRuntime(TestCase):
    def setUp(self):
        f = mixed.MixedReferenceTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        here = Path(__file__).resolve().parent
        pace = here if (here/"audio_pace_policy.py").exists() else here.parents[2]/"fanren-work/scripts"
        self.enterContext(patch.object(sys,"path",[str(pace),*sys.path]))
        ctx = direction.context((here/"project-policy.json").read_bytes())
        profile, scope, roles = fe.compile_profile(f.spec, f.inputs)
        row = scope["rows"]["004"]
        text = row["spoken_text"] = "甲"*73+"，"*9+"。"+"乙"*80+"，"*11+"。"
        slot = lambda a,b: fc.role_source.source_slot("004",row,a,b)
        self.parent = parent = slot(0,len(text))
        self.a,self.b = slot(0,83),slot(83,len(text))
        g = profile["groups"]["C1"]
        g["targets"][parent["id"]] = parent["sha256"]
        g["units"][parent["id"]] = 153
        parts = {}
        for part, other, units in ((self.a,self.b,73),(self.b,self.a,80)):
            a,b = part["start"],part["end"]
            plan = direction.budget(f.contract,dict(row,spoken_text=text[a:b]),units,ctx)
            parts[part["id"]] = dict(parent=parent,slot=part,sibling=other,units=units,projection="a"*64,
                plan_sha256=fe.digest(fe.canonical(dict(plan,policy_file_sha256=ctx[2]))),
                byte_range=[3*a,3*b])
        profile["segments"] = dict(parts=parts,projection="a"*64)
        self.enterContext(patch.object(fc,"installed",return_value=f.spec))
        self.enterContext(patch.object(fc.first_registry,"binding"))
        self.enterContext(patch.object(fc,"compile_profile",return_value=(profile,scope,roles)))
        self.enterContext(patch.object(fc.EpisodeCast,"pace_context",return_value=ctx))
        def context(rows,adapter,held,base=None):
            return SimpleNamespace(rows=rows,core=mv,controls=SimpleNamespace(plain=lambda _:None),
                                   model_path=Path("fixture"),adapter_sha256=adapter,base=base)
        self.enterContext(patch.object(mv,"load_context",side_effect=context))
        self.cast = lambda s,attempt=0: fc.EpisodeCast(f.issue,s["id"],attempt,f.execution)
        self.text = text

    def test_each_slot_replays_exactly_and_binds_parent(self):
        versions = set()
        for part in (self.a,self.b):
            obj = self.cast(part)
            profile = obj.native_profile()
            preview = obj.native_job(profile,{},plan_new=True,plan_only=True)
            claim = dict(ticket=obj.binding)
            ctx, job = obj.native_job(profile,claim,plan_new=True)
            slot = obj.slot
            self.assertEqual(preview,job.subject(slot))
            self.assertEqual(ctx.units[slot]["spoken_text"],self.text[part["start"]:part["end"]])
            self.assertEqual(ctx.units[slot]["source_slot"],part)
            self.assertEqual(obj.binding["segment"]["parent"],self.parent)
            _, replay = obj.native_job(profile,claim)
            self.assertEqual(replay.subject(slot),preview)
            versions.add(obj.claim_subject()["version"])
            with patch.dict(claim["generation_plan"],draft_instruction="漂移"),self.assertRaises(ValueError):
                obj.native_job(profile,claim)
            with patch.dict(obj.binding["segment"],plan_sha256="b"*64):
                with self.assertRaises(ValueError):
                    obj.native_job(profile,{},plan_new=True,plan_only=True)
            retry = self.cast(part,1)
            self.assertEqual(retry.recording_action,"recording.rework")
            self.assertNotEqual(retry.claim,obj.claim)
            self.assertNotEqual(retry.binding["registration_id"],obj.binding["registration_id"])
        self.assertEqual(len(versions),2)

    def test_whole_is_not_a_new_slot(self):
        whole = self.cast(self.parent)
        self.assertEqual(whole.observed()["status"],"unclaimed")
        with self.assertRaisesRegex(ValueError,"whole turn"):
            whole.plan()
        with self.assertRaisesRegex(ValueError,"whole turn"):
            whole.submit()

    def test_production_preview_and_temporary_charge_use_same_ticket(self):
        left, right = self.cast(self.a), self.cast(self.b)
        with self.assertRaises(ValueError):
            right.plan()
        for i, obj in enumerate((left, right), 1):
            before = obj.plan()
            self.assertFalse(before["execution_permitted"])
            self.assertEqual(before["recording.claim"], [obj.claim_subject()])
            self.assertEqual(before["recording.produce"][0]["resource"], obj.slot)
            self.assertEqual(before["projected"]["calls"], i)
            actual = fc.first_quota.reserve(obj.folder, obj.binding, obj.recording_action,
                                            mv.WALL_SECONDS, obj.spec["limits"])
            self.assertEqual(actual, before["projected"])
            with self.assertRaises(ValueError):
                obj.plan()

    def test_no_inputs_before_authorized_dispatch(self):
        import first_join
        obj = self.cast(self.a)
        spec = dict(obj.spec, segments={"projection":"a"*64})
        run = obj.execution
        coords = dict(obj.binding, run_id=run["run_id"], window_id=run["window_id"], owner_id=spec["writer"])
        with patch.object(fc,"installed",return_value=spec),patch.object(first_join,"_actor") as actor, \
             patch.object(first_join,"_window",return_value=coords) as window, \
             patch.object(fc.first_registry,"binding") as library:
            with self.assertRaisesRegex(ValueError,"current dispatch"):
                fc.EpisodeCast(spec["issue_id"],obj.slot)
            actor.side_effect = PermissionError("wrong role")
            with self.assertRaises(PermissionError):
                self.cast(self.a)
            actor.side_effect = None
            window.side_effect = ValueError("late")
            with self.assertRaisesRegex(ValueError,"late"):
                self.cast(self.a)
            window.side_effect = None
            for field in ("registration_id","slot_id","freeze_sha256","grant_id"):
                with patch.dict(coords, **{field:"wrong"}), self.assertRaisesRegex(ValueError,"different slot"):
                    self.cast(self.a)
            with self.assertRaisesRegex(ValueError,"different slot"):
                self.cast(self.a,1)
            library.assert_not_called()
            current = self.cast(self.a)
            library.assert_called_once()
            ctx = SimpleNamespace(runtime=SimpleNamespace(PYTHON="python"),core=SimpleNamespace(RUNTIME=Path(".")))
            self.assertEqual(current.command(ctx,"entry")[-3:],list(run.values()))
            receipt = dict(run,run_id="00000000-0000-0000-0000-000000000123")
            self.assertEqual(current.command(ctx,"entry",ticket=receipt)[-3:],list(receipt.values()))
            with self.assertRaisesRegex(ValueError,"selected predecessor"):
                fc.EpisodeCast(spec["issue_id"],self.b["id"],0,run,(obj.slot,0))
            second = fc.binding(current.profiles,self.b["id"])
            window.return_value = dict(second,run_id=run["run_id"],window_id=run["window_id"],owner_id=spec["writer"])
            spec["selected"] = {obj.slot:0}
            prior = fc.EpisodeCast(spec["issue_id"],obj.slot,0,run,(self.b["id"],0))
            with self.assertRaisesRegex(ValueError,"read-only"):
                prior.plan()
