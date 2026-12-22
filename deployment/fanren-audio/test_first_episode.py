from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import wave
import io
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

import first_episode as fe
import first_cast as fc
import managed_voice as mv
import role_cast
import role_window


def uid(index):
    return str(UUID(int=index))


class FirstEpisodeTests(TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.tmp).resolve()
        self.folder = self.root/"clou900-0901"
        self.inputs = self.folder/"inputs"
        self.inputs.mkdir(parents=True)
        self.issue = uid(3)
        self.common = dict(workspace_id=uid(1),project_id=uid(2),issue_id=self.issue,episode="09-01",version="v1")
        self.spec = dict(self.common,schema="fanren.first-episode/v1",enabled=True,count=4,roles=2,
                         issue_number=900,pilot_turns=["P001"],directory=self.folder.name,text_grant=uid(4),text_attachment=uid(5),
                         writer=uid(6),lead=uid(7),reviewer=uid(8),grant_id=uid(9),detector="frame_rms",
                         valid_from="2026-01-01T00:00:00Z",valid_until="2026-12-31T00:00:00Z",
                         contracts={},limits=dict(fc.first_quota.LIMITS),freeze_execution=uid(11))
        self.spec["source"] = self.put("source.md",b"fixture")
        rows=[("甲","早安"),("乙","好啊"),("甲","走吧"),("甲","好的")]
        tsv = ["turn\trole\tdirection\tsource\ttext\tsha256\tvoice_contract"]
        spoken = b""
        turns = []
        for n,(role,text) in enumerate(rows,1):
            key = "P%03d"%n
            h = fe.digest(text.encode())
            turns.append(dict(id=key,role=role,source="A",line=n,start_byte=len(spoken),
                              end_exclusive=len(spoken)+len(text.encode()),sha256=h))
            tsv.append("\t".join([key,role,"轻声","A",text,h,"UNVERIFIED"]))
            spoken+=text.encode()+b"\n"
        self.spec["spoken"] = self.put("spoken.txt",spoken)
        self.spec["tsv"] = self.put("raw.tsv",("\n".join(tsv)+"\n").encode())
        self.mapping = dict(source_sha256=self.spec["source"]["sha256"],spoken_sha256=fe.digest(spoken),
                            turns=turns,grant=uid(4),attachment=uid(5),encoding="UTF-8 LF")
        self.spec["mapping"]=self.put("map.json",self.mapping)
        self.spec["freeze"]=self.put("freeze.json",dict(self.common,source_sha256=self.spec["tsv"]["sha256"],
            map_sha256=self.spec["mapping"]["sha256"],spoken_sha256=fe.digest(spoken),execution_id=uid(11)))
        ref=io.BytesIO()
        with wave.open(ref,"wb") as wav:
            wav.setparams((1,2,24000,0,"NONE","NONE"))
            wav.writeframes(b"\x00\x00"*120)
        registry={}
        for n,role in enumerate(["甲","乙"],1):
            text=rows[n-1][1]
            voice=dict(character_id="C"+str(n),identity_note="C"+str(n),speaker=role,
                       episode_scope=self.common,issue_id=self.issue,episode="09-01",text_version="v1",
                       source_sha256=self.spec["tsv"]["sha256"],freeze_sha256=self.spec["freeze"]["sha256"],
                       language="Chinese",model=mv.MODEL_ID,model_revision=mv.MODEL_REVISION,
                       model_manifest_sha256=mv.MANIFEST_SHA,model_path="fixture",seed=n,preset="fixture",
                       instruct="轻声",spoken_text=text,revision="1",registry_id="sample"+str(n),
                       approval_id=uid(15+n),reference=self.put("ref%d.wav"%n,ref.getvalue()),
                       generation=dict(max_new_tokens=1024),preset_voice_dialect="Chinese")
            self.spec["contracts"][role]=dict(self.put("voice%d.json"%n,voice),first=self.slot(n),
                                              representative=self.slot(3 if n==1 else 2))
            registry[voice["registry_id"]]=dict(approval_id=voice["approval_id"],revision=voice["revision"],
                character_id=voice["character_id"],contract_sha256=self.spec["contracts"][role]["sha256"],
                reference_sha256=voice["reference"]["sha256"])
        self.spec["registry"]=self.put("registry.json",dict(references=registry))
        self.enterContext(patch.object(role_cast,"ROOT",self.root))
        self.execution=dict(run_id=uid(20),window_id=uid(21),dispatch_id=uid(22))

        self.index_fixture()

    def index_fixture(self):
        idx=dict(execution_permitted=False,issue_id=uid(3),project_id=uid(2),pilot_turns=self.spec["pilot_turns"],
                 expires_at=self.spec["valid_until"],roles={"甲":{"turns":["P001","P003","P004"]},"乙":{"turns":["P002"]}},
                 limits=dict(first_including_pilot=100,defect_retake=20,retake_per_segment=2,claims=120,
                             calls=120,gpu_seconds=14400,concurrency=1,failures_count=True),
                 sources={k:self.spec[v] for k,v in (("script","source"),("mapping","mapping"),
                           ("spoken","spoken"),("check_only","tsv"))},
                 turns=[dict(row,unicode_codepoints=2,direction_sha256=fe.digest("轻声".encode()))
                        for row in self.mapping["turns"]])
        self.spec["reference_index"]=dict(self.put("index.json",idx),attachment=uid(60))
        return idx

    def slot(self,n):
        return "T%03d_000_002"%n

    def put(self,name,data):
        raw = data if type(data)==bytes else fe.canonical(data)
        (self.inputs/name).write_bytes(raw)
        return dict(file=name,sha256=fe.digest(raw))

    def materialize(self,n,retry=0):
        with patch.object(fc,"installed",return_value=self.spec):
            return fc.EpisodeCast(self.issue,self.slot(n),retry,self.execution)

    def test_builtin_requires_matching_declaration_contract_and_registry(self):
        ref = self.spec["contracts"]["乙"]
        contract = fe.load((self.inputs/ref["file"]).read_bytes())
        reg = fe.load((self.inputs/"registry.json").read_bytes())
        entry = reg["references"][contract["registry_id"]]
        self.spec["builtin_presets"] = {"乙":"uncle_fu"}
        def compile_voice(**changes):
            ref.update(self.put("voice2.json",dict(contract, **changes)))
            entry["contract_sha256"] = ref["sha256"]
            self.spec["registry"] = self.put("registry.json",reg)
            return fe.compile_profile(self.spec,self.inputs)
        contract["preset"]="uncle_fu"
        with self.assertRaises(ValueError):
            compile_voice()
        del contract["reference"]
        with self.assertRaises(ValueError):
            compile_voice()
        del entry["reference_sha256"]
        entry["builtin_preset"]="uncle_fu"
        self.assertEqual(compile_voice()[0]["groups"]["C2"]["voice"],"uncle_fu/2")
        for changes in (dict(model=mv.BASE_ID),dict(spoken_text="错词"),dict(preset="aiden"),
                        dict(model_revision="other"),dict(approval_id="")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                compile_voice(**changes)
        for presets in ({}, {"乙":"uncle_fu","丙":"eric"}, {"乙":"unknown"}):
            self.spec["builtin_presets"]=presets
            with self.assertRaises(ValueError):
                compile_voice(preset=presets.get("乙","uncle_fu"))
        self.spec.update(builtin_presets={"乙":"uncle_fu"},required_base=["乙"])
        with self.assertRaises(ValueError):
            compile_voice()

    def test_empty_release_never_runs(self):
        with self.assertRaises(ValueError):
            fc.EpisodeCast(self.issue,self.slot(1))
        self.spec.update(enabled=False,contracts={})
        result=fe.inspect(self.spec,self.inputs)
        self.assertEqual(result["unverified_in_tsv"],4)
        self.assertFalse(result["execution_permitted"])
        with self.assertRaises(ValueError):
            self.materialize(1)
        self.assertEqual(list(self.folder.iterdir()),[self.inputs])

    def test_no_slot_loss_or_double_count(self):
        profile,scope,_=fe.compile_profile(self.spec,self.inputs)
        self.assertEqual(len(scope["cast"]),4)
        groups=profile["groups"]
        self.assertEqual(len(set().union(*(g["targets"] for g in groups.values()))),4)
        for n,expect in [(1,()),(2,()),(3,(1,)),(4,(1,3))]:
            obj=self.materialize(n)
            self.assertEqual(fc.prerequisites(obj.group,obj.slot),tuple(map(self.slot,expect)))
            self.assertEqual(obj.observed()["status"],"unclaimed")
            self.assertEqual(obj.binding["character_id"],"C2" if n==2 else "C1")
        attempts=[self.materialize(1,i) for i in range(3)]
        self.assertEqual(len({c.claim for c in attempts}),3)
        self.assertEqual(len({c.action_key() for c in attempts}),3)
        with self.assertRaises(ValueError):
            self.materialize(1,3)

    def test_frozen_inputs_are_exact(self):
        for patching in ({"roles":1},{"count":3},{"issue_id":uid(30)},{"reviewer":uid(6)},
                         {"directory":"../other"},{"contracts":{"乙":self.spec["contracts"]["乙"]}}):
            with patch.dict(self.spec,patching),self.assertRaises((KeyError,ValueError)):
                self.materialize(1)
        self.mapping["turns"][1]["id"]="P001"
        self.spec["mapping"]=self.put("map.json",self.mapping)
        with self.assertRaisesRegex(ValueError,"mapping mismatch"):
            fe.compile_turns(self.spec,self.inputs)

    def test_voice_and_anchor_must_match(self):
        ref=self.spec["contracts"]["甲"]
        with patch.dict(ref,representative=self.slot(1)),self.assertRaises(ValueError):
            self.materialize(1)
        file=self.inputs/ref["file"]
        original=json.loads(file.read_bytes())
        for change in [dict(model="Base"),dict(speaker="乙"),dict(approval_id=""),dict(issue_id=uid(50))]:
            ref.update(self.put(file.name,dict(original,**change)))
            with self.assertRaises(ValueError):
                self.materialize(1)
        ref.update(self.put(file.name,original))
        (self.inputs/"ref1.wav").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"hash mismatch"):
            self.materialize(1)

    def test_live_recheck_stops_on_actor_window_and_missing_decisions(self):
        actor=dict(workspace=uid(1),project=uid(2),issue=uid(3),agent=uid(6),task=uid(20))
        def read(*args):
            if args[0]=="project":
                return dict(id=uid(2),workspace_id=uid(1),lead_type="agent",lead_id=uid(7))
            if args[1]=="get":
                return dict(id=uid(3),identifier="CLOU-900",project_id=uid(2),workspace_id=uid(1),
                            assignee_type="agent",assignee_id=uid(6),status="in_progress",blocked_count=0)
            coords=dict(obj.binding,run_id=uid(20),window_id=uid(21),owner_id=uid(6))
            return [dict(id=uid(22),issue_id=uid(3),author_type="agent",author_id=uid(6),
                         source_task_id=uid(20),revision=1,content="/note\nFANREN-ROLE-DISPATCH/1 "+
                         json.dumps(coords,sort_keys=True))]
        self.enterContext(patch.object(fc,"attest"))
        guard=SimpleNamespace(resolve=lambda a:(actor,None,[]))
        self.enterContext(patch.dict("sys.modules",guard_writer=guard))
        self.enterContext(patch.object(fc,"installed",return_value=self.spec))
        for n in [3,4]:
            obj=self.materialize(n)
            obj.clock=lambda:datetime(2026,12,1,tzinfo=timezone.utc)
            obj.read=read
            with self.assertRaises(KeyError):
                obj.live()
        obj=self.materialize(1)
        obj.clock=lambda:datetime(2026,12,1,tzinfo=timezone.utc)
        obj.read=read
        with patch.dict(actor,agent=uid(42)),self.assertRaisesRegex(ValueError,"identity"):
            obj.live()
        with patch.dict(self.spec,valid_until="2026-11-30T01:00:00Z"),self.assertRaisesRegex(ValueError,"period"):
            obj.live()
        with patch.object(fc,"shared_window",side_effect=ValueError("closed")),self.assertRaisesRegex(ValueError,"closed"):
            obj.live()
        with patch.object(fc,"shared_window",return_value={"id":uid(21)}):
            self.assertEqual(obj.live()["window"]["id"],uid(21))
        self.assertEqual(list(self.folder.iterdir()),[self.inputs])

    def test_no_debit_on_guard_denial_and_no_replay_after_crash(self):
        obj=self.materialize(1)
        with patch.object(role_cast.Cast,"protected",side_effect=PermissionError()),self.assertRaises(PermissionError):
            obj.protected("recording.claim",lambda:None)
        self.assertFalse((self.folder/"first-quota.sqlite3").exists())
        with self.assertRaisesRegex(ValueError,"reconcile previous Guard"):
            self.materialize(2).plan()
        obj.pending_path().unlink()  # fixture only, simulated proof that Guard denied
        with patch.object(role_cast.Cast,"protected",side_effect=lambda _,effect:effect()),patch.object(obj,"live"):
            with self.assertRaises(OSError):
                obj.protected("recording.claim",lambda:(_ for _ in ()).throw(OSError("lost")))
            with self.assertRaisesRegex(ValueError,"reconcile previous Guard"):
                self.materialize(2).plan()
            obj.pending_path().unlink()  # fixture only, simulated reconciliation
            with self.assertRaisesRegex(ValueError,"charged"):
                obj.protected("recording.claim",lambda:None)

    def test_revoked_after_claim_retains_pending_without_local_debit(self):
        obj=self.materialize(1)
        with patch.object(role_cast.Cast,"protected",side_effect=lambda _,effect:effect()), \
             patch.object(obj,"live",side_effect=PermissionError("revoked")), self.assertRaises(PermissionError):
            obj.protected("recording.claim",lambda:self.fail("attempted write"))
        self.assertTrue(obj.pending_path().exists())
        self.assertFalse((self.folder/"first-quota.sqlite3").exists())
        with self.assertRaisesRegex(ValueError,"reconcile previous Guard"):
            obj.ensure_ready()

    def test_plan_and_supervised_subjects_match_without_execution(self):
        obj=self.materialize(1)
        controls=SimpleNamespace(plain=lambda _:None)
        core=SimpleNamespace(pin=mv.pin)
        ctx=SimpleNamespace(rows=obj.scope["rows"],adapter_sha256="e"*64,model_path=Path("fixture"),
                            core=core,controls=controls)
        profile=SimpleNamespace(SCOPE=obj.scope,FIRST_SHA=obj.profile["freeze_sha256"],
                                ROLES=obj.roles,engine=fc.role_source),ctx
        def plan(anchor,text,intent):
            return dict(schema=role_cast.PLAN_SCHEMA,status="ready",text_sha256=fe.digest(text.encode()),
                        maximum_generation_calls=1,voice={key:anchor[key] for key in role_cast.VOICE_FIELDS},
                        policy_version="c"*64,policy_file_sha256="a"*64,draft_instruction=intent,
                        generation=dict(max_new_tokens=260))
        with patch.object(obj,"native_profile",return_value=profile),patch.object(obj,"plan_generation",side_effect=plan):
            proposal=obj.plan()
            _,job=obj.native_job(profile,dict(ticket=obj.binding),plan_new=True)
        self.assertEqual(proposal["recording.claim"],[obj.claim_subject()])
        self.assertEqual(proposal["recording.produce"],[job.subject(obj.slot)])
        self.assertEqual(job.extra["purpose"],"episode_first_take")
        self.assertEqual(self.materialize(1,1).job_purpose,"episode_defect_retake")
        self.assertEqual(proposal["projected"]["first"],1)
        self.assertEqual(list(self.folder.iterdir()),[self.inputs])

    def receive_fixture(self,files):
        # Exercise the receiver in the existing test workspace. All bytes are
        # isolated fixtures, with no operational keys or installed enrollment.
        import first_release
        dst=self.root/"received"
        dst.mkdir()
        for name,data in files.items():
            with (dst/name).open("xb") as f:
                f.write(data)
        pin=fe.digest(files["SHA256.json"])
        self.assertEqual(first_release.verify(dst,pin),pin)
        return dst

    def test_private_candidate_rejects_unpinned_and_disabled_inputs(self):
        import first_release
        self.enterContext(patch.object(first_release,"baseline",return_value=fe.load(fe.canonical(self.spec))))
        src=self.put("fixture.json",self.spec)
        spec=self.inputs/src["file"]
        shared={key:b"isolated" for key in first_release.SHARED}
        with self.assertRaises(ValueError):
            first_release.assemble(spec,"0"*64,self.inputs,shared,None)
        with self.assertRaises(KeyError):
            first_release.assemble(spec,src["sha256"],self.inputs,shared,None)
        self.enterContext(patch.object(fc,"attest"))
        self.enterContext(patch.object(fc,"current_project"))
        files=first_release.assemble(spec,src["sha256"],self.inputs,shared,None)
        self.assertIn(src["sha256"].encode(),files["first_cast.py"])
        self.assertEqual(fc.ENROLLED,{})
        disabled=self.put("disabled.json",dict(self.spec,enabled=False))
        with self.assertRaisesRegex(ValueError,"missing approved contracts"):
            first_release.assemble(self.inputs/disabled["file"],disabled["sha256"],self.inputs,shared,None)

    def test_private_publisher_or_receiver_only(self):
        import first_release
        self.enterContext(patch.object(first_release,"baseline",return_value=self.spec))
        self.enterContext(patch.object(fc,"attest"))
        self.enterContext(patch.object(fc,"current_project"))
        src=self.put("fixture.json",self.spec)
        dst=self.root/"candidate"
        args=(self.inputs/src["file"],src["sha256"],self.inputs,dst,
              {key:b"isolated" for key in first_release.SHARED},None)
        if os.name=="posix":
            manifest=first_release.build(*args)
            self.assertEqual(manifest,fe.digest((dst/"SHA256.json").read_bytes()))
            self.assertEqual(dst.stat().st_mode & 0o777,0o700)
            with self.assertRaisesRegex(ValueError,"new physical directory"):
                first_release.build(*args)
        else:
            with self.assertRaisesRegex(ValueError,"private publishing host"):
                first_release.build(*args)
            self.assertFalse(dst.exists())

    def test_receiver_checks_pinned_manifest_inventory_and_content(self):
        import first_release
        self.enterContext(patch.object(first_release,"baseline",return_value=self.spec))
        self.enterContext(patch.object(fc,"attest"))
        self.enterContext(patch.object(fc,"current_project"))
        src=self.put("fixture.json",self.spec)
        files=first_release.assemble(self.inputs/src["file"],src["sha256"],self.inputs,
                                     {key:b"isolated" for key in first_release.SHARED},None)
        pin=fe.digest(files["SHA256.json"])
        dst=self.receive_fixture(files)
        with self.assertRaisesRegex(ValueError,"hash mismatch"):
            first_release.verify(dst,"0"*64)
        extra=dst/"other.txt"
        extra.write_bytes(b"extra")
        with self.assertRaisesRegex(ValueError,"inventory"):
            first_release.verify(dst,pin)
        extra.unlink()
        (dst/"role_cast.py").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError,"hash mismatch"):
            first_release.verify(dst,pin)
        (dst/"role_cast.py").unlink()
        with self.assertRaisesRegex(ValueError,"inventory"):
            first_release.verify(dst,pin)

    def test_reject_unrelated_gpu_owner_and_quality_hold(self):
        foreign=uid(42)
        row=dict(author_type="agent",author_id=foreign,content="x")
        with patch.object(role_window,"payload",return_value=True),patch.object(
                role_window,"read_windows",return_value=({uid(16):{}},{})):
            with self.assertRaisesRegex(ValueError,"another owner"):
                fc.shared_window(lambda *args:[row],dict(owner_id=uid(6),issue_id=self.issue))
        with self.assertRaisesRegex(ValueError,"quality hold"):
            fc.review(uid(10),self.issue,dict(status="complete",slot_id=self.slot(1),registration_id=uid(9),
                job=dict(actual_exit_code=0,own_job_active_processes_after=0),terminal_sha256="0"*64,
                wav_sha256="1"*64,disposition="quality_hold"),"pass",uid(8),None)

    def test_publisher_and_writer_check_real_evidence_protocol(self):
        import first_release
        spec=self.spec
        spec.update(freeze_attachment=spec["text_attachment"],freeze_issue=uid(45),freeze_parent=uid(46),
                    freeze_approval=uid(47),freeze_review=uid(48),evidence=dict(lead=uid(49),reviewer=uid(50),freeze=uid(51)))
        subject=dict(operation_id=f'script-freeze/{uid(45)}/v1',resource=uid(5),version=spec["source"]["sha256"],
                     workspace_id=uid(1),project_id=uid(2),issue_id=uid(45),parent_id=uid(46),
                     purpose="internal_script_freeze",script_version="v1")
        key=fe.digest(fe.canonical([uid(2),"artifact.freeze",subject]))
        spec["freeze_execution"]=str(fc.uuid5(fc.NAMESPACE_URL,"guard.operation/v1/"+key))
        self.enterContext(patch.object(first_release,"baseline",return_value=fe.load(fe.canonical(spec))))
        freeze=fe.load((self.inputs/"freeze.json").read_bytes())
        freeze["execution_id"]=spec["freeze_execution"]
        spec["freeze"]=self.put("freeze.json",freeze)
        reg=fe.load((self.inputs/"registry.json").read_bytes())
        for ref in spec["contracts"].values():
            contract=fe.load((self.inputs/ref["file"]).read_bytes())
            contract["freeze_sha256"]=spec["freeze"]["sha256"]
            ref.update(self.put(ref["file"],contract))
            reg["references"][contract["registry_id"]]["contract_sha256"]=ref["sha256"]
        spec["registry"]=self.put("registry.json",reg)
        h=fe.digest(fe.canonical({k:v for k,v in spec.items() if k!="evidence"}))
        born="2026-01-01T00:00:00Z"
        notes=[]
        for n in (49,50,51):
            msg="/note\n\nFIRST-INPUTS/1 "+h
            if n==51:
                msg=(f'SCRIPT-FREEZE/1 {spec["freeze_execution"]}\n负责人冻结台本 v1，仅限内部制作输入。'
                     f'附件 {uid(5)}，SHA-256 {spec["source"]["sha256"]}。'
                     f'批准 {uid(47)}，独审 {uid(48)}。不含领用、录音或发布许可。')
            notes.append(dict(issue_id=uid(45) if n==51 else self.issue,id=uid(n),revision=1,created_at=born,
                author_type="agent",author_id=uid(8) if n==50 else uid(7),source_task_id=uid(n+10),
                parent_id=uid(46),content=msg))
        project=dict(id=uid(2),workspace_id=uid(1),lead_type="agent",lead_id=uid(7))
        def read(*cmd):
            if cmd[0]=="project":
                return project
            if cmd[1]=="get":
                return dict(id=cmd[2],project_id=uid(2),workspace_id=uid(1))
            if cmd[1]=="runs":
                return [dict(id=c["source_task_id"],issue_id=c["issue_id"],status="completed",agent_id=c["author_id"],
                             started_at=born,completed_at=born) for c in notes]
            return notes
        ref=self.put("approved.json",spec)
        shared={key:b"fixture" for key in first_release.SHARED}
        for change in [dict(author_id=uid(9)), dict(parent_id=uid(8)), dict(revision=2)]:
            with patch.dict(notes[-1],change),self.assertRaises(ValueError):
                first_release.assemble(self.inputs/ref["file"],ref["sha256"],self.inputs,shared,read)
        for change in (dict(lead_id=uid(12)),dict(id=uid(12)),dict(lead_type="member")):
            with patch.dict(project,change),self.assertRaisesRegex(ValueError,"project or lead changed"):
                first_release.assemble(self.inputs/ref["file"],ref["sha256"],self.inputs,shared,read)
        dst=self.receive_fixture(first_release.assemble(self.inputs/ref["file"],ref["sha256"],self.inputs,shared,read))
        with patch.object(fc,"ENTRY",dst/"first_cast.py"),patch.dict(fc.ENROLLED,{self.issue:ref["sha256"]}):
            fc.attest(fc.installed(self.issue),read)
            with patch.dict(notes[0],content="changed"),self.assertRaises(ValueError):
                fc.attest(fc.installed(self.issue),read)

    def test_pilot_is_a_global_gate_even_for_another_roles_first_and_retry(self):
        from unittest.mock import Mock
        self.spec["pilot_turns"]=["P001","P003"]
        self.index_fixture()
        self.spec["selected"]={self.slot(1):0,self.slot(3):0}
        for n in (2,4):
            for retry in (0,1):
                obj=self.materialize(n,retry)
                obj.check_actor=Mock()
                obj.prior=Mock(side_effect=lambda slot,*args: (_ for _ in ()).throw(
                    ValueError("pilot not accepted")) if slot==self.slot(3) else None)
                obj.read=lambda *args: (dict(id=uid(2),workspace_id=uid(1),lead_type="agent",lead_id=uid(7))
                    if args[0]=="project" else dict(id=uid(3),identifier="CLOU-900",project_id=uid(2),
                    workspace_id=uid(1),assignee_type="agent",assignee_id=uid(6),status="in_progress",blocked_count=0))
                with patch.object(fc,"attest"),self.assertRaisesRegex(ValueError,"pilot not accepted"):
                    obj.live()
                self.assertEqual([c.args[0] for c in obj.prior.call_args_list if c.args[2]=="pass"],
                                 [self.slot(1),self.slot(3)])
        obj=self.materialize(3)
        self.assertEqual(fc.prerequisites(obj.group,obj.slot,obj.profile["pilot_slots"]),(self.slot(1),))
        last=self.materialize(4)
        self.assertEqual(fc.prerequisites(last.group,last.slot,last.profile["pilot_slots"]),
                         (self.slot(1),self.slot(3)))
        self.assertFalse((self.folder/"first-quota.sqlite3").exists())

    def test_invalid_or_cyclic_pilot_rejected_and_one_turn_role_not_counted_twice(self):
        for pilots in [[],["P000"],["P001","P001"],["P003"],["P001","P004"]]:
            with patch.dict(self.spec,pilot_turns=pilots),self.assertRaisesRegex(ValueError,"pilot"):
                self.index_fixture()
                self.materialize(1)
        self.spec["pilot_turns"]=["P001","P002"]
        self.index_fixture()
        only=self.materialize(2)
        self.assertEqual(fc.prerequisites(only.group,only.slot,only.profile["pilot_slots"]),())
        obj=self.materialize(3)
        self.assertEqual(fc.prerequisites(obj.group,obj.slot,obj.profile["pilot_slots"]),
                         (self.slot(1),self.slot(2)))

    def test_enabled_profile_requires_index(self):
        del self.spec["reference_index"]
        with self.assertRaises((ValueError,KeyError)):
            self.materialize(1)

    def test_index_cross_checks_turns_roles_pilot_and_limits_and_cannot_launch(self):
        idx=self.index_fixture()
        def bind():
            self.spec["reference_index"]=dict(self.put("index.json",idx),attachment=uid(60))
        bind()
        with self.assertRaises(ValueError):
            fe.inspect(idx,self.inputs)
        self.assertTrue(fe.inspect(self.spec,self.inputs)["reference_index_checked"])
        for obj,change in [(idx,dict(pilot_turns=["P002"])),(idx["roles"]["乙"],dict(turns=["P003"])),
                           (idx["turns"][0],dict(direction_sha256="0"*64)),(idx["limits"],dict(claims=2))]:
            with patch.dict(obj,change),self.assertRaises(ValueError):
                bind()
                self.materialize(1)
        bind()
        (self.inputs/"index.json").unlink()
        with self.assertRaises(FileNotFoundError):
            self.materialize(1)

    def test_live_reads_issue_once_per_check_and_revalidates_next_round(self):
        from collections import Counter
        obj=self.materialize(4)
        obj.check_actor=lambda _: None
        coords=dict(obj.binding,run_id=uid(20),window_id=uid(21),owner_id=uid(6))
        comments=[dict(id=uid(22),issue_id=self.issue,author_type="agent",author_id=uid(6),
                       source_task_id=uid(20),revision=1,content="/note\nFANREN-ROLE-DISPATCH/1 "+
                       json.dumps(coords,sort_keys=True))]
        attempts={}
        runs=[]
        born="2026-01-01T00:00:00Z"
        obj.spec["selected"]={}
        obj.spec["decisions"]={}
        obj.profile["pilot_slots"]=tuple(map(self.slot,range(10,17)))
        for n in [1,3,*range(10,17)]:
            slot=self.slot(n)
            obj.spec["selected"][slot]=0
            obj.spec["decisions"][slot]={"0":dict(review=uid(n+100),adoption=uid(n+200))}
            attempts[slot]=dict(status="complete",job={"actual_exit_code":0,"own_job_active_processes_after":0},
                                disposition="review_candidate",slot_id=slot,registration_id=uid(n+300),
                                wav_sha256="1"*64,terminal_sha256="2"*64)
            for author,decision,k in [(uid(8),"pass",100),(uid(7),"adopt",200)]:
                body=dict(issue=self.issue,decision=decision,slot=slot,registration=uid(n+300),
                          wav="1"*64,terminal="2"*64)
                comments.append(dict(id=uid(n+k),issue_id=self.issue,revision=1,created_at=born,author_type="agent",
                                     author_id=author,source_task_id=uid(n+k+400),
                                     content="/note\n\nFIRST-TAKE/1 "+fe.canonical(body).decode()))
                runs.append(dict(id=uid(n+k+400),agent_id=author,issue_id=self.issue,
                                 status="completed",started_at=born,completed_at=born))
        calls=Counter()
        def read(*args):
            calls[args]+=1
            if args[0]=="project":
                return dict(id=uid(2),workspace_id=uid(1),lead_type="agent",lead_id=uid(7))
            if args[:3]==("issue","get",self.issue):
                return dict(id=uid(3),identifier="CLOU-900",project_id=uid(2),workspace_id=uid(1),
                            assignee_type="agent",assignee_id=uid(6),status="in_progress",blocked_count=0)
            if args==("issue","comment","list",self.issue,"--full"):
                return comments
            if args==("issue","runs",self.issue):
                return runs
            if args==("issue","comment","list",uid(24),"--thread",uid(25),"--full"):
                return []
            self.fail(args)
        def attest(_,reader):
            reader("issue","comment","list",uid(24),"--thread",uid(25),"--full")
            reader("issue","comment","list",self.issue,"--thread",uid(26),"--full")
            reader("issue","runs",self.issue)
        obj.read=read
        with patch.object(fc,"attest",side_effect=attest),patch.object(fc,"shared_window",return_value={}), \
                patch.object(fc,"EpisodeCast",side_effect=lambda _,s,a:SimpleNamespace(observed=lambda:attempts[s])):
            obj.live()
            self.assertEqual(sum(calls.values()),5)
            self.assertTrue(all(n==1 for n in calls.values()))
            with patch.dict(comments[-1],revision=2),self.assertRaises(ValueError):
                obj.live()
            self.assertTrue(all(n==2 for n in calls.values()))
            runs.pop()
            with self.assertRaises(ValueError):
                obj.live()
            self.assertTrue(all(n==3 for n in calls.values()))

    def test_release_baseline_rejects_foreign_card_or_changed_index_and_pilots(self):
        import first_release
        base=first_release.baseline()
        self.assertFalse(base["enabled"])
        self.assertEqual(base["issue_id"],"01a29102-9ef6-7976-830f-79c2f0d475af")
        self.assertEqual(base["reference_index"]["sha256"],
                         "9bb2374066c85a45b3dcd96859a27a2567793c5893f7d989b13adbb48cef92c9")
        self.assertEqual(base["pilot_turns"],["P001","P052","P053","P054","P055","P056","P057"])
        first_release.check_baseline(base)
        for change in (dict(issue_id=self.issue),dict(pilot_turns=base["pilot_turns"][:-1]),
                       dict(reference_index=None),dict(reference_index=dict(base["reference_index"],sha256="0"*64))):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError,"foreign release input"):
                first_release.check_baseline(dict(base,**change))
        with patch.object(first_release,"HERE",self.inputs):
            (self.inputs/"first-179.json").write_bytes(fe.canonical(base))
            with self.assertRaisesRegex(ValueError,"baseline changed"):
                first_release.baseline()
