"""Zero-consumption tests shared by the isolated Mac and Win candidate."""
from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

import first_cast as fc
import first_episode as fe
import first_identity as identity
import first_quota as quota
import first_registry as registry
import first_release as release
import managed_voice as mv
import test_first_episode as episode
import test_first_reference as mixed

uid = episode.uid


class Access(unittest.TestCase):
    put = mixed.MixedReferenceTests.put
    slot = mixed.MixedReferenceTests.slot
    read = mixed.MixedReferenceTests.read
    index_fixture = mixed.MixedReferenceTests.index_fixture
    rebind = mixed.MixedReferenceTests.rebind
    materialize = episode.FirstEpisodeTests.materialize

    def setUp(self):
        mixed.MixedReferenceTests.setUp(self)
        self.spec.update(library_reader=uid(66), writer_runtime=uid(90))
        entry = {k:self.approved[k] for k in ("registry_id","revision","approval_id","contract_sha",
                        "wav_sha","text_sha","model","model_revision","model_manifest_sha256")}
        self.export = dict(schema="fanren.library-readback/v1", scope=self.common, purpose="internal_episode",
                           reader=uid(66), valid_until=self.spec["valid_until"],active=True,
                           source_sha256="0"*64,revision="r1",references={"C1":entry})
        self.spec["library"]=self.put("library.json",self.export)

    def test_reader_rechecks_and_tamper_cannot_reuse_proof(self):
        proof=registry.note(self.spec)
        self.assertEqual(registry.binding(self.spec,self.inputs),self.spec["library"]["sha256"])
        for changes in (dict(active=False), dict(reader=uid(5)), dict(purpose="publish"),
                        dict(valid_until="2026-12-01T00:00:00Z"),dict(references={})):
            self.spec["library"]=self.put("library.json",dict(self.export,**changes))
            with self.assertRaises(ValueError):
                registry.binding(self.spec,self.inputs)
            self.assertNotEqual(proof,registry.note(self.spec))
        self.export["references"]["C1"]["wav_sha"]="9"*64
        self.spec["library"]=self.put("library.json",self.export)
        with self.assertRaisesRegex(ValueError,"Library binding"):
            self.materialize(1)

    def test_reviewed_snapshot_and_native_author(self):
        doc=registry.note(self.spec)
        self.spec["evidence"]=dict(library=uid(81),lead=uid(82),reviewer=uid(83))
        when="2026-12-02T00:00:00Z"
        row=dict(id=uid(81),author_type="agent",author_id=uid(66),source_task_id=uid(84),
                 issue_id=self.issue,revision=1,content=doc,created_at=when)
        run=dict(id=uid(84),agent_id=uid(66),issue_id=self.issue,status="completed",
                 started_at=when,completed_at=when)
        def read(*a):
            return [run] if a[1]=="runs" else [row]
        fc.native_note(self.issue,uid(81),uid(66),doc,read)
        for change in (dict(revision=2),dict(author_id=uid(7)),dict(content=doc+"!")):
            with patch.dict(row,change),self.assertRaises(ValueError):
                fc.attest(self.spec,read)
        with patch.dict(self.spec,library_reader=uid(6)), self.assertRaises(ValueError):
            fc.attest(self.spec,read)
        with patch.dict(run,status="running"), self.assertRaises(ValueError):
            fc.attest(self.spec,read)

    def test_current_project_reader(self):
        base=release.baseline()
        roles=base["roles_binding"]
        self.assertEqual(roles["lead"],roles["library_reader"])
        spec=dict(base,**roles,enabled=True,base_approvals={"C001":{}})
        release.check_baseline(spec)
        card=dict(id=spec["issue_id"],project_id=spec["project_id"],workspace_id=spec["workspace_id"])
        project=dict(id=card["project_id"],workspace_id=card["workspace_id"],
                     lead_id=roles["lead"],lead_type="agent")
        grant=dict(spec["resource_mandate"],sha256=fe.digest(b"fixture"))
        source=dict(id=grant["comment"],issue_id=grant["issue"],author_type="member",
                    author_id=grant["member"],revision=1,content="fixture")
        with self.assertRaisesRegex(ValueError,"resource mandate changed"):
            release.check_baseline(dict(spec,resource_mandate=None))
        spec["resource_mandate"]=grant
        def read(kind,op,key,*args):
            if op=="comment":
                return [source]
            if key==grant["issue"]:
                return dict(card,id=key)
            return card if kind=="issue" else project
        self.assertIs(fc.current_project(spec,read),card)
        for target,change in ((project,dict(lead_id=uid(12))), (project,dict(archived_at="now")),
                              (card,dict(project_id=uid(12))), (card,dict(workspace_id=uid(12))),
                              (source,dict(revision=2)),(source,dict(author_id=uid(42))),
                              (source,dict(content="altered")),(source,dict(deleted_at="now")),
                              (spec,dict(library_reader=uid(66)))):
            with patch.dict(target,change),self.assertRaises(ValueError):
                fc.current_project(spec,read)
        with self.assertRaisesRegex(ValueError,"unappointed"):
            release.check_baseline(dict(spec,resource_mandate=base["resource_mandate"],
                                        lead=uid(12),library_reader=uid(12)))

    def test_lead_readback_needs_independent_source_in_existing_review(self):
        spec = self.spec
        spec["library_reader"] = spec["lead"]
        self.export.update(reader=spec["lead"],source_sha256="4"*64)
        spec["library"]=self.put("library.json",self.export)
        with self.assertRaisesRegex(ValueError,"independent Library"):
            registry.binding(spec,self.inputs)
        origin = dict(record_id="fixture",revision="r1",sha256="4"*64)
        spec["library_origin"]=origin
        self.assertEqual(registry.binding(spec,self.inputs),spec["library"]["sha256"])
        for change in (dict(record_id=""),dict(revision="other"),dict(sha256="5"*64)):
            with patch.dict(origin,change),self.assertRaises(ValueError):
                registry.binding(spec,self.inputs)
        with patch.dict(spec["registry"],sha256=origin["sha256"]),self.assertRaises(ValueError):
            registry.binding(spec,self.inputs)
        spec["evidence"]=dict(library=uid(71),lead=uid(72),reviewer=uid(73))
        # Observe the actual expected note before unrelated freeze checks.
        captured=[]
        def capture(issue,note,author,body,read):
            captured.append((author,body))
            if author==spec["lead"] and note==uid(72):
                raise StopIteration
        with patch.object(fc,"native_note",side_effect=capture),self.assertRaises(StopIteration):
            fc.attest(spec,None)
        self.assertEqual(captured[1][0],spec["reviewer"])
        self.assertTrue(captured[1][1].endswith("\nLIBRARY-SOURCE/1 "+fe.digest(fe.canonical(origin))))
        self.assertNotIn("LIBRARY-SOURCE",captured[2][1])

    def test_native_identity_reservation_and_scope(self):
        actor=dict(task=uid(12),workspace=uid(1),project=uid(2),issue=uid(3),agent=uid(6))
        now=datetime(2026,12,1,tzinfo=timezone.utc)
        result=identity.diagnose(self.spec,actor,uid(12),now)
        self.assertEqual(len(result["simulated_rejections"]),3)
        self.assertFalse(result["execution_permitted"])
        for key in actor:
            with self.assertRaises(ValueError):
                identity.verify(self.spec,dict(actor,**{key:uid(99)}),uid(12),now)
        with self.assertRaises(ValueError):
            identity.verify(self.spec,actor,uid(12),datetime(2026,12,30,23,59,tzinfo=timezone.utc),185)
        base=release.baseline()
        for key in base['roles_binding']:
            bad=dict(base,enabled=True,**base['roles_binding'])
            bad[key]=uid(98)
            with self.assertRaisesRegex(ValueError,"unappointed"):
                release.check_baseline(bad)

    def test_guarded_preview_uses_real_pace_planner(self):
        here=Path(__file__).resolve().parent
        source=here if (here/"audio_pace_policy.py").exists() else here.parents[2]/"fanren-work/scripts"
        self.enterContext(patch.object(sys,"path",[str(source),*sys.path]))
        target=self.root/"audio-speed-runtime/pace-v1"
        target.mkdir(parents=True)
        (target/"project-policy.json").write_text(json.dumps(dict(minimum_ratio_bps=7500,
                                      target_minimum_ratio_bps=9500,target_maximum_ratio_bps=10500)))
        controls=SimpleNamespace(plain=lambda _:None)
        def context(rows,adapter,held,base=None):
            return SimpleNamespace(rows=rows,core=mv,controls=controls,model_path=Path("fixture"),
                                   adapter_sha256=adapter,base=base)
        with patch.object(fc,"installed",return_value=self.spec),patch.object(mv,"load_context",side_effect=context):
            obj=self.materialize(1)
            profile=obj.native_profile()
            with self.assertRaisesRegex(ValueError,"frozen generation plan"):
                obj.native_job(profile,dict(ticket=obj.binding))
            subject=obj.plan()["recording.produce"][0]
            claim=dict(ticket=obj.binding)
            ctx,job=obj.native_job(profile,claim,plan_new=True)
            self.assertEqual(subject,job.subject(obj.slot))
            self.assertEqual(ctx.units[obj.slot]["instruct"],"")
            self.assertNotIn(self.text,json.dumps(claim,ensure_ascii=False))
            self.assertIn("generate_voice_clone",subject["operation_id"])
            self.assertEqual(list(self.folder.iterdir()),[self.inputs])
            with patch.dict(ctx.base,role="another"),self.assertRaises(ValueError):
                job.subject(obj.slot)
            quota.reserve(self.folder,obj.binding,quota.PRODUCE,180,quota.LIMITS)
            # A different model, grant or registration cannot buy a second first take.
            with self.assertRaises(ValueError):
                quota.reserve(self.folder,dict(obj.binding,preset="other",registration_id=uid(92),
                              grant_id=uid(94)),quota.PRODUCE,180,quota.LIMITS)
