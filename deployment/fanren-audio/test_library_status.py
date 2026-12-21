"""Synthetic controlled-source declarations. No CLI, production data or files."""
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import first_cast
import first_registry as reg
import first_release
import voice_inputs
import voice_sources


def uid():
    return str(uuid4())


class LibraryStatus(TestCase):
    def setUp(self):
        self.spec = s = first_release.baseline()
        s.update(s["roles_binding"])
        s.update(valid_until="2099-01-01T00:00:00Z", reviewer=uid(),library_origin=reg.origin(s))
        s["evidence"]=dict(library=uid(),reviewer=uid())
        self.start = "2026-12-22T01:00:00Z"
        self.end = "2026-12-22T01:00:20Z"
        self.issue, self.parent = s["issue_id"],s["resource_mandate"]["issue"]
        self.run = dict(id=uid(),agent_id=s["lead"],issue_id=self.issue,status="completed",
                        started_at=self.start,completed_at=self.end)
        self.review_run = dict(self.run,id=uid(),agent_id=s["reviewer"],started_at="2026-12-22T01:00:21Z",
                               completed_at="2026-12-22T01:01:21Z")
        self.review = dict(author_id=s["reviewer"],id=s["evidence"]["reviewer"],source_task_id=self.review_run["id"])
        self.note = dict(id=s["evidence"]["library"],issue_id=self.issue,author_type="agent",author_id=s["lead"],
                         revision=1,parent_id=None,source_task_id=self.run["id"],content=reg.declaration(s),
                         created_at="2026-12-22T01:00:05Z")
        self.decision = uid()
        self.rows = {self.issue:[self.note], self.parent:[dict(self.note,id=self.decision,issue_id=self.parent,
                    created_at="2026-12-20T00:00:00Z",content="original")]}
        self.current=self.enterContext(patch.object(first_cast,"current_project"))
        self.source=self.enterContext(patch.object(voice_inputs,"inspect",return_value={"sources":{}}))
        self.enterContext(patch.object(voice_inputs,"confirmed",return_value=({"comment":self.decision},{})))

    def read(self,*a):
        if a[1]=="runs":
            return [self.run,self.review_run]
        rows=self.rows[a[3]]
        if "--roots-only" in a:
            return [dict(r,reply_count=0) for r in rows]
        return rows

    def status(self):
        return reg.status(self.spec,self.read)

    def test_current_source_and_review_order(self):
        observed=reg.verify_review(self.spec,self.read,self.review)
        self.assertEqual(observed["comment"],self.note["id"])
        self.assertFalse(observed["execution_permitted"])
        self.assertEqual(self.source.call_args.kwargs,dict(issuing=True))
        with patch.dict(self.review_run,started_at=self.end),self.assertRaises(ValueError):
            reg.verify_review(self.spec,self.read,self.review)
        with patch.dict(self.spec["evidence"],library=uid()), self.assertRaises(ValueError):
            reg.verify_review(self.spec,self.read,self.review)
        self.current.side_effect=ValueError("lead changed")
        with self.assertRaises(ValueError):
            self.status()

    def test_native_source_and_local_snapshot_must_agree(self):
        import voice_catalog
        name, role, aid = "voice", "R", uid()
        entry = dict(registry_id="record",revision="1",material=dict(model="base",model_revision="v1",
                     wav_sha="1"*64,text_sha="2"*64,contract_sha="3"*64))
        doc = dict(entries={name:entry},sources={})
        self.spec.update(required_base=[name],base_approvals={role:{}},input_approval={"comment":self.decision})
        self.source.return_value = doc
        refs=reg.native_references(self.spec,doc,{name:aid})
        pin=reg.digest(reg.canonical(refs))
        self.spec.update(library=dict(provider="voice-register/v1",references_sha256=pin))
        snap=dict(refs[name],role=role,speaker=name,approved=True,purpose="internal_episode",
                  episode_scope=voice_catalog.scope(self.spec))
        with patch.object(voice_inputs,"confirmed",return_value=(self.spec["input_approval"],{name:aid})), \
                patch.object(reg,"asset",return_value=reg.canonical(snap)):
            self.assertEqual(reg.binding(self.spec,None),pin)
            self.assertEqual(self.status()["status"],"source_designated")
            with patch.dict(entry["material"],wav_sha="4"*64), self.assertRaises(ValueError):
                self.status()
            with patch.object(reg,"asset",return_value=reg.canonical(dict(snap,approval_id=uid()))), \
                    self.assertRaises(ValueError):
                reg.binding(self.spec,None)

    def test_replay_wrong_source_and_expiry(self):
        for change in (dict(author_id=uid()),dict(content=self.note["content"]+" "),dict(parent_id=uid()),
                       dict(revision=2),dict(restricted=True),dict(deleted_at="then")):
            with patch.dict(self.note,change),self.assertRaises(ValueError):
                self.status()
        with patch.dict(self.run,status="running"), self.assertRaises(ValueError):
            self.status()
        with patch.dict(self.spec,valid_until="2000-01-01T00:00:00Z"),self.assertRaises(ValueError):
            self.status()
        with patch.dict(self.spec["voice_register"],sha256="b"*64),self.assertRaises(ValueError):
            self.status()
        self.rows[self.issue].append(dict(self.note,id=uid()))
        with self.assertRaises(ValueError):
            self.status()
        self.rows[self.issue].clear()
        with self.assertRaises(ValueError):
            self.status()

    def test_later_cross_card_stop_of_independent_review(self):
        self.rows[self.parent].append(dict(self.note,id=uid(),issue_id=self.parent,
            content=voice_sources.STOP+self.spec["evidence"]["reviewer"]))
        with self.assertRaisesRegex(ValueError,"stop or conflict"):
            self.status()

    def test_stop_on_either_card(self):
        for issue in self.rows:
            for target in (self.note["id"], self.decision,self.spec["voice_register"]["comment"]):
                self.rows[issue].append(dict(self.note,id=uid(),issue_id=issue,content=voice_sources.STOP+target))
                with self.assertRaises(ValueError):
                    self.status()
                self.rows[issue].pop()
