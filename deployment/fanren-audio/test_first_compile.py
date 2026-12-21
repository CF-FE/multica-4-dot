"""No native requests, physical models or business credentials."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import first_cast
import first_compile as compiler
import first_direction as direction
import first_episode as fe
import managed_voice as mv
import test_first_episode as fixtures
import test_first_reference as mixed


class DirectionTest(unittest.TestCase):
    put=fixtures.FirstEpisodeTests.put
    slot=fixtures.FirstEpisodeTests.slot
    index_fixture=fixtures.FirstEpisodeTests.index_fixture
    materialize=fixtures.FirstEpisodeTests.materialize

    def setUp(self):
        fixtures.FirstEpisodeTests.setUp(self)
        here=Path(__file__).resolve().parent
        pace=here if (here/"audio_pace_policy.py").exists() else here.parents[2]/"fanren-work"/"scripts"
        self.enterContext(patch.object(sys,"path",[str(pace),*sys.path]))
        policy=here/"project-policy.json" if pace==here else pace.parent/"workflows/pace/project-policy.json"
        self.context=compiler.context(policy.read_bytes())
        ref=self.spec["contracts"]["乙"]
        self.contract=c=fe.load(fe.asset(self.inputs,ref))
        del c["reference"]
        c.update(character_id="C139",identity_note="C139",preset="eric",preset_voice_dialect="sichuan_dialect",
                 generation=dict(do_sample=True,subtalker_dosample=True,temperature=0.7,top_k=50,top_p=0.9,
                                 subtalker_temperature=0.7,subtalker_top_k=50,subtalker_top_p=0.9,
                                 max_new_tokens=1024,repetition_penalty=1.05,non_streaming_mode=True),
                 direction_schema=direction.SCHEMA,role_style=dict(tone="gentle",cadence="natural"),
                 instruct="温和清楚。")

    def project(self,**kw):
        return direction.project(dict(self.contract,**kw),"好啊","轻声",2,self.context)

    def test_direction_and_replay(self):
        c=self.contract
        plan=self.project()
        self.assertEqual(plan["role_style"],c["role_style"])  # no C139 legacy style override
        self.assertIn("温和清楚，轻声",plan["draft_instruction"])
        self.assertEqual(plan["generation"]["max_new_tokens"],128)
        slot=self.slot(2)
        c["turn_plans"]={slot:fe.digest(fe.canonical(plan))}
        self.spec["builtin_presets"]={"乙":"eric"}
        ref=self.spec["contracts"]["乙"]
        ref.update(self.put(ref["file"],c))
        registry=fe.load(fe.asset(self.inputs,self.spec["registry"]))
        entry=registry["references"]["sample2"]
        del entry["reference_sha256"]
        entry.update(character_id="C139",builtin_preset="eric",contract_sha256=ref["sha256"])
        self.spec["registry"]=self.put("registry.json",registry)
        obj=self.materialize(2)
        ctx=SimpleNamespace(rows=obj.scope["rows"],core=mv,controls=SimpleNamespace(plain=lambda _:None),
                            adapter_sha256="e"*64,model_path="fixture",versions={},
                            runtime=SimpleNamespace(CURRENT_CONTROLS_SHA="0"*64))
        profile=SimpleNamespace(SCOPE=obj.scope,FIRST_SHA=obj.profile["freeze_sha256"],
                                ROLES=obj.roles,engine=first_cast.role_source),ctx
        claim=dict(ticket=obj.binding)
        with patch.object(obj,"pace_context",return_value=self.context):
            preview=obj.native_job(profile,{},plan_new=True,plan_only=True)
            live,job=obj.native_job(profile,claim,plan_new=True)
        self.assertEqual(job.subject(slot),preview)
        replay,worker=obj.native_job(profile,claim)
        self.assertEqual(worker.subject(slot),preview)
        for context,writer in ((live,job),(replay,worker)):
            request=writer.request_binding(context,slot,writer.output)
            for field,value in (("instruct",plan["draft_instruction"]),("generation",plan["generation"]),
                                ("language","Chinese"),("preset","eric"),("max_generation_calls",1)):
                self.assertEqual(request[field],value)
        claim["generation_plan"]["draft_instruction"]+="变更"
        with self.assertRaises(ValueError):
            obj.native_job(profile,claim)

    def test_filtering_types_and_wrong_scene(self):
        for bad in (dict(seed=True),dict(seed=2**32),dict(instruct="语速放慢。"),
                    dict(role_style=dict(tone="unknown",cadence="compact")),
                    dict(generation=dict(self.contract["generation"],top_p=True)),
                    dict(generation=dict(self.contract["generation"],extra=True)),
                    dict(preset_voice_dialect="Chinese")):
            with self.assertRaises(ValueError):
                self.project(**bad)
        pin={"x":fe.digest(fe.canonical(self.project()))}
        for plan in (self.project(instruct="压住声音。"),
                     direction.project(self.contract,"好啊","惊讶",2,self.context),
                     direction.project(self.contract,"好的","轻声",2,self.context)):
            with self.assertRaises(ValueError):
                direction.match(pin,"x",plan)

    def test_whole_turn_shortfall_never_auto_splits(self):
        row=dict(spoken_text="甲"*73+"。"+"乙"*80+"。",performance="沉稳")
        c=dict(self.contract,generation=dict(self.contract["generation"],max_new_tokens=480))
        plan=compiler.budget(c,row,153,self.context)
        self.assertEqual(plan["status"],"resource_limit")
        self.assertEqual(plan["token_budget"]["required_tokens"],602)
        split=compiler.split_option(c,row,self.context)
        self.assertEqual([x["units"] for x in split],[73,80])
        self.assertEqual(split[0]["end"],split[1]["start"])
        self.assertIsNone(compiler.split_option(c,dict(row,spoken_text="甲"*153+"。"),self.context))

    def test_enrolled_cast_cannot_drop_a_builtin_or_repin_an_edited_plan(self):
        issue=self.spec["issue_id"]
        with patch.dict(direction.CONTRACT_PINS,{issue:"0"*64}):
            self.spec.update(builtin_presets={},required_base=[],voice_register={"revision":1},
                             detector="sample_peak")
            with self.assertRaisesRegex(ValueError,"roster"):
                fe.compile_profile(self.spec,self.inputs)
        c=self.contract
        rows,pieces=fe.compile_turns(self.spec,self.inputs)
        label="乙"
        key=fe.digest(fe.canonical([label,c["registry_id"],c["approval_id"]]))
        ref=self.spec["contracts"][label]
        c["turn_plans"]={self.slot(2):fe.digest(fe.canonical(self.project()))}
        record=dict(contract=c,first=ref["first"],representative=ref["representative"],
                    execution_permitted=False,approval_snapshot=None)
        pin=fe.digest(fe.canonical({key:fe.digest(fe.canonical(record))}))
        with patch.dict(direction.CONTRACT_PINS,{issue:pin}):
            ref.update(self.put(ref["file"],c))
            direction.check_contracts(self.spec,self.inputs,rows,{label:pieces[label]})
            c["instruct"]="冷静。"
            c["turn_plans"][self.slot(2)]=fe.digest(fe.canonical(self.project()))
            ref.update(self.put(ref["file"],c))
            with self.assertRaisesRegex(ValueError,"different contract set"):
                direction.check_contracts(self.spec,self.inputs,rows,{label:pieces[label]})


class PairTest(unittest.TestCase):
    def test_in_memory_compare_is_not_approval(self):
        fixture=mixed.MixedReferenceTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        raw=fe.canonical(fixture.original)
        record=dict(execution_permitted=False,contract=fixture.contract,
                    approval_snapshot=dict(fixture.approved,approved=False))
        self.assertEqual(compiler.match_pair(record,raw,fixture.wav),fe.digest(fe.canonical(record)))
        for original,wav in ((raw+b" ",fixture.wav),(raw,fixture.wav+b" ")):
            with self.assertRaises(ValueError):
                compiler.match_pair(record,original,wav)
        record["approval_snapshot"]["approved"]=True
        with self.assertRaises(ValueError):
            compiler.match_pair(record,raw,fixture.wav)
