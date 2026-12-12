"""Real detector, real recheck and dispatch order. Fake native & model-free fixtures only."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4
import io
import json
import shutil
import sys
import unittest
import wave

import audio_cycle
import pace_gate
import repair_review
from production_cycle.engine import Conflict


def uid():
    return str(uuid4())


class Repair(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root / "cycle/locks").mkdir(parents=True)
        audio = root/"fanren-audio"
        (audio/"pace").mkdir(parents=True)
        (root/"production_cycle").mkdir()
        here = Path(__file__).parent
        for name in ("pause_repair.py", "engine.py"):
            shutil.copy(here.parent/"production_cycle"/name, root/"production_cycle")
        for name in ("audio_pace.py","audio_pace_policy.py","dialogue_pace.py"):
            shutil.copy(define_scripts()/name, audio/"pace")
        shutil.copy(here/"pause_preview.py", audio)
        self.enterContext(patch.object(pace_gate, "__file__", str(audio/"pace_gate.py")))
        self.enterContext(patch.object(pace_gate,"MEASURE",audio/"pace/dialogue_pace.py"))
        self.reg, self.issue, self.agent, self.reviewer, self.run, self.parent = [uid() for i in range(6)]
        self.execution, self.verification, attachment = uid(), uid(), uid()
        self.stamp = "2026-12-12T06:00:00Z"
        self.site = SimpleNamespace(workspace_id=uid(), project_id=uid(), task_id=self.issue,
            unit_id="unit", target_version="original", prior_registration_id=None, question_key="source",
            origin=SimpleNamespace(parent_comment_id=self.parent),
            facts=dict(transcript_revision="1", transcript_sha256="t", line_text="a",
                       voice_reference="v", segment_id="s", episode_id="e", segments=["a"]))
        self.comments = {}
        self.attachments = {}
        self.runs = [dict(id=self.run, workspace_id=self.site.workspace_id, issue_id=self.issue,
                          agent_id=self.agent, status="running", trigger_comment_id=self.parent)]
        self.posts = 0
        self.lost = False
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setparams((1, 2, 24000, 0, "NONE", "NONE"))
            w.writeframes(b"\x00\x04"*9600 + b"\x00\x00"*48000 + b"\x00\x04"*9600)
        self.wav = buf.getvalue()
        self.digest = sha256(self.wav).hexdigest()
        self.comments[self.execution] = self.row(self.execution, "execution",
            [self.upload(attachment, self.execution, "original.wav", self.wav)])
        self.comments[self.verification] = dict(self.row(self.verification, "verification", []),
                                                author_id=self.reviewer, source_task_id=uid())
        self.observation = dict(registration_id=self.reg,application_artifact_version="original",
             verification_artifact_version="original",outcome="not_met",
             execution=dict(event_id=self.execution,evidence_ref=self.execution),
             verification=dict(event_id=self.verification,evidence_ref=self.verification))
        self.measurement = dict(artifact_sha256=self.digest,segments=[dict(sha256=self.digest)],
                                effective_frames=67200,sample_rate_hz=24000)
        self.review = dict(checks={"target_defect":"fail"}, outcome="not_met",
                           speed_measurement=self.measurement)
        self.standard = dict(reference_id="ref", reference_characters=10,
                 measurement_unit="unit",reference_sample_rate_hz=24000,
                 reference_effective_frames=24000,minimum_ratio_bps=8000,
                 slots=[dict(pronounced_han_characters=12)])
        self.reader = Mock()
        self.reader.carried_standard.return_value=(self.standard,None)
        self.enterContext(patch.dict(sys.modules,audio_speed_renewal=self.reader))
        thread=SimpleNamespace(site=self.site,comments=self.comments,
            receipt=lambda cid,kind,author:(self.review if kind=="verification" else
                                          {"artifact_version":"original"},self.stamp),
            reference=lambda k:k,in_scope=lambda r:r["issue_id"]==self.issue)
        pilot=SimpleNamespace(thread=lambda s:thread,current=self.current)
        h=SimpleNamespace(issue=self.issue, agent=self.agent, run=self.run, parent=self.parent,
            root=root, pilot=pilot, site=self.site, thread=thread, select=lambda reg:None,
            prep=dict(producer_id=self.agent,reviewer_id=self.reviewer),
            find_successor=lambda reg:None, native=self.native, check_policy=lambda:None,
            plan=Mock(),assert_run=lambda:None, freeze=Mock(),resume=Mock(), schedule=Mock())
        h.pace_hold=lambda reg:audio_cycle.Owner.pace_hold(h,reg)
        self.h=h

    def row(self, key, body, files):
        return dict(id=key, content=body, attachments=files, issue_id=self.issue, revision=1,
                    author_type="agent",author_id=self.agent,created_at=self.stamp,
                    source_task_id=self.run, parent_id=self.parent)

    def upload(self, key,cid,name,data):
        self.attachments[key]=(name,data)
        return dict(id=key,comment_id=cid,filename=name,issue_id=self.issue,workspace_id=self.site.workspace_id,
                    uploader_type="agent",uploader_id=self.agent,size_bytes=len(data),created_at=self.stamp,
                    content_type="audio/wave" if name.endswith(".wav") else "application/json")

    def current(self,reg,path):
        return dict(reference=dict(registration_id=self.reg,revision=1),status="not_met",
                    current=True,observation=self.observation)

    def native(self,*args):
        if args[:2]==("attachment","download"):
            name,data=self.attachments[args[2]]
            (Path(args[-1])/name).write_bytes(data)
            return {"id":args[2]}
        if args[:2]==("agent","get"):
            return dict(id=self.reviewer,workspace_id=self.site.workspace_id,archived_at=None)
        if args[:2]==("project","get"):
            return dict(workspace_id=self.site.workspace_id,lead_type="agent",lead_id=self.agent)
        if args[:3]==("issue","comment","list"):
            return list(self.comments.values())
        if args[:2]==("issue","runs"):
            return self.runs
        if args[:3]==("issue","comment","add"):
            self.posts+=1
            cid=uid()
            files=[]
            for i,arg in enumerate(args):
                if arg=="--attachment":
                    f=Path(args[i+1])
                    files.append(self.upload(uid(),cid,f.name,f.read_bytes()))
            body=args[args.index("--content")+1]
            self.assertIn("mention://agent/"+self.reviewer,body)
            self.assertNotIn("FANREN-ADR005",body)
            self.comments[cid]=self.row(cid,body,files)
            self.runs.append(dict(id=uid(),agent_id=self.reviewer,workspace_id=self.site.workspace_id,
                                  issue_id=self.issue,trigger_comment_id=cid))
            if self.lost:
                raise TimeoutError
            return {"id":cid}
        raise AssertionError(args)

    def test_automatic_after_transfers_instead_of_renewing(self):
        from datetime import datetime
        h=self.h
        h.pilot.confirmed_registration=lambda reg: {"first_effective_action":{"original":True}}
        self.observation["recorded_at"]="2026-02-01T00:00:00+00:00"
        h.cutover=lambda:"2026-01-01T00:00:00+00:00"
        h.runtime=SimpleNamespace(instant=datetime.fromisoformat)
        h.profile=Mock()
        h.listen=lambda value:audio_cycle.Owner.listen(h,value)
        for _ in range(2):
            self.assertEqual(audio_cycle.Owner.followup(h,self.reg)["handoff"]["status"],"review_linked")
        self.assertEqual(self.posts,1)
        h.schedule.assert_not_called()
        h.resume.assert_not_called()

    def test_private_and_existing_successor_transfer_instead_of_execution(self):
        from contextlib import nullcontext
        h=self.h
        h.profile=Mock()
        h.pilot.rules=Mock()
        db=Mock()
        db.execute.return_value.fetchone.return_value={"receipt":'{"target":{"registration_revision":2}}'}
        h.pilot.rules.transaction.return_value=nullcontext(db)
        h.pilot.state=Mock(return_value=({},None,{}))
        h.check=Mock(return_value={"status":"unclaimed"})
        h.ready=Mock()
        h.private_hold=lambda:audio_cycle.Owner.private_hold(h)
        h.site.facts.update(minimum_ratio_bps=8000)
        target=SimpleNamespace(**vars(h.site))
        target.prior_registration_id=self.reg
        h.site=target
        # select on the shadow host restores the exact prior unit.
        from copy import copy
        original=copy(h)
        original.site=self.site
        with patch.object(pace_gate,"copy",return_value=original):
            result=audio_cycle.Owner.resume(h,uid())
        self.assertEqual(result["review_kind"],"pause_repair")
        h.ready.assert_not_called()
        h.check.return_value={"status":"complete"}
        self.assertEqual(audio_cycle.Owner.resume(h,uid()),{"status":"complete"})
        self.assertEqual(self.posts,0)

    def test_recheck_is_read_only_then_renew_transfers_once(self):
        a=pace_gate.recheck(self.h,self.reg)
        self.assertEqual(a["review_kind"],"pause_repair")
        self.assertEqual(self.posts,0)
        r=audio_cycle.advance(self.h,self.reg,"new direction")
        for _ in range(2):
            self.assertEqual(audio_cycle.Owner.listen(self.h,r)["handoff"]["status"],"review_linked")
        self.assertEqual(self.posts,1)
        self.h.plan.assert_not_called()
        self.h.freeze.assert_not_called()
        self.h.resume.assert_not_called()
        self.h.schedule.assert_not_called()
        self.assertEqual(sha256(self.wav).hexdigest(),self.digest)

    def test_native_queue_can_receive_after_own_source_review(self):
        self.runs.append(dict(id=self.comments[self.verification]["source_task_id"], agent_id=self.reviewer,
                              issue_id=self.issue, workspace_id=self.site.workspace_id))
        result=self.h.pace_hold(self.reg)
        self.assertEqual(repair_review.deliver(self.h,result)["status"],"review_linked")
        self.assertEqual(self.posts,1)

    def test_lost_ack_and_unseen_intent_never_resend(self):
        result=self.h.pace_hold(self.reg)
        self.lost=True
        with self.assertRaises(TimeoutError):
            repair_review.deliver(self.h,result)
        self.assertEqual(repair_review.deliver(self.h,result)["status"],"review_linked")
        self.comments.pop(self.runs[-1]["trigger_comment_id"])
        self.assertEqual(repair_review.deliver(self.h,result)["status"],"reconcile")
        self.assertEqual(self.posts,1)

    def test_existing_manual_copy_and_reviewer_in_flight(self):
        result=self.h.pace_hold(self.reg)
        self.comments["old"]={"content":"停顿修复 "+self.digest,"id":"old","attachments":[{}]}
        self.assertEqual(repair_review.deliver(self.h,result)["status"],"reconcile")
        del self.comments["old"]
        self.runs.append(dict(id=uid(), agent_id=self.reviewer))
        self.assertEqual(repair_review.deliver(self.h,result)["status"],"reconcile")
        self.assertEqual(self.posts,0)

    def test_review_scope_and_corrupt_readback(self):
        result=self.h.pace_hold(self.reg)
        with patch.dict(self.h.prep,reviewer_id=uid()),self.assertRaises(Conflict):
            repair_review.deliver(self.h,result)
        self.assertEqual(self.posts,0)
        result1=repair_review.deliver(self.h,result)
        item=self.comments[result1["comment_id"]]["attachments"][0]
        self.attachments[item["id"]]=(item["filename"],b"bad")
        with self.assertRaises(Conflict):
            repair_review.deliver(self.h,result)
        self.assertEqual(self.posts,1)

    def test_no_repair_if_other_defect_or_unsafe_gap(self):
        self.review['checks']['voice']='fail'
        self.assertIsNone(self.h.pace_hold(self.reg))
        del self.review['checks']['voice']
        self.standard['slots'][0]['pronounced_han_characters']=1
        self.assertIsNone(self.h.pace_hold(self.reg))
        self.assertEqual(self.posts,0)

    def test_policy_drift_blocks_and_private_missing_proof_stops(self):
        result=self.h.pace_hold(self.reg)
        self.h.check_policy=Mock(side_effect=ValueError("drift"))
        with self.assertRaises(ValueError):
            repair_review.deliver(self.h,result)
        self.assertEqual(self.posts,0)
        self.h.profile=Mock()
        self.site.prior_registration_id=self.reg
        self.site.facts["minimum_ratio_bps"]=8000
        self.reader.carried_standard.side_effect=ValueError("missing")
        with self.assertRaisesRegex(ValueError,"missing"):
            audio_cycle.Owner.private_hold(self.h)


def define_scripts():
    return pace_gate.PROJECT/"scripts"
