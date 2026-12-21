from copy import deepcopy
from datetime import datetime, timezone
import tempfile
from pathlib import Path
import unittest
from uuid import uuid4

import first_episode as fe
import managed_voice as voice
import voice_catalog as reg
import first_release
import voice_readback


def uid():
    return str(uuid4())


class Catalog(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.posts = 0
        self.writer, self.lead = uid(), uid()
        parent, issue, msg, run = uid(), uid(), uid(), uid()
        self.project = dict(id=uid(), workspace_id=uid(), lead_type="agent", lead_id=self.lead)
        self.card = dict(id=issue, workspace_id=self.project["workspace_id"], project_id=self.project["id"],
                         assignee_id=self.lead, status="backlog")
        when = "2026-01-01T00:00:00Z"
        content = self.writer+" "+issue
        self.source = dict(issue_id=parent, id=msg, author_id=self.lead, author_type="agent", revision=1,
                           source_task_id=run, created_at=when, content=content)
        self.run = dict(id=run, issue_id=parent, agent_id=self.lead, status="completed",
                        started_at=when, completed_at=when)
        idx = fe.canonical(dict(project_id=self.project["id"], issue_id=issue, execution_permitted=False,
                                roles={"a":{"turns":["P001"]},"b":{"turns":["P002"]}},
                                pilot_turns=["P001"], turns=[dict(id="P001",role="a"),dict(id="P002",role="b")]))
        sha = fe.digest(content.encode())
        spec = self.spec = dict(workspace_id=self.project["workspace_id"], project_id=self.project["id"],
                                issue_id=issue, episode="01-01", version="v1", valid_until="2099-01-01T00:00:00Z",
                                lead=self.lead, catalog_writer=self.writer, reference_index=dict(sha256=fe.digest(idx)),
                                catalog_mandate=dict(issue=parent,comment=msg,sha256=sha),
                                roles=2, count=2, required_base=[], pilot_turns=["P001"])
        material = dict(model=voice.MODEL_ID, model_revision=voice.MODEL_REVISION, preset="eric")
        self.doc = reg.build(spec,idx,dict(a=material,b=material),{msg:sha})
        spec["catalog_digest"] = fe.digest(fe.canonical(self.doc))

    def read(self,*args):
        if args[0]=="project":
            return self.project
        if args[0]=="user":
            return dict(id=self.writer)
        if args[1]=="get":
            return dict(self.card,id=args[2])
        if args[1]=="runs":
            return [] if args[2]==self.card["id"] else [self.run]
        return self.rows if args[3]==self.card["id"] else [self.source]

    def post(self,*args):
        self.posts += 1
        self.rows.append(dict(id=uid(),author_type="member",author_id=self.writer,
                              issue_id=self.card["id"],revision=1,content=args[args.index("--content")+1]))
        return self.rows[-1]

    def publish(self):
        return reg.publish(self.spec,self.doc,self.read,self.post)

    def test_single_receipt_after_lost_ack(self):
        def lost(*args):
            self.post(*args)
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            reg.publish(self.spec,self.doc,self.read,lost)
        self.spec["voice_register"] = self.publish()
        self.assertEqual(self.spec["voice_register"], self.publish())
        result = reg.readback(self.spec,self.read)
        self.assertFalse(result["execution_permitted"])
        a, b = result["entries"].values()
        self.assertNotEqual(a["registry_id"], b["registry_id"])
        self.assertEqual(a["revision"], b["revision"])
        self.assertEqual(self.posts,1)

    def test_foreign_writer_mandate_run_or_edited_input(self):
        for target,key,value in ((self.project,"lead_id",uid()),(self.source,"revision",2),
                                 (self.run,"status","running"),(self.run,"agent_id",uid()),
                                 (self.spec,"catalog_writer",uid()),(self.card,"status","in_progress"),
                                 (self.doc,"execution_permitted",True)):
            prior=target[key]
            target[key]=value
            with self.assertRaises(ValueError):
                self.publish()
            target[key]=prior
        self.assertEqual(self.posts,0)

    def test_edit_revocation_conflict_or_wrong_scope(self):
        self.spec["voice_register"]=self.publish()
        row = self.rows[0]
        for change in (dict(revision=2),dict(author_id=uid()),dict(deleted_at="now"),dict(restricted=True),
                       dict(content=row["content"]+" "),dict(parent_id=uid()),dict(issue_id=uid())):
            self.rows=[dict(row,**change)]
            with self.assertRaises(ValueError):
                reg.readback(self.spec,self.read)
        self.rows=[row,row]
        with self.assertRaises(ValueError):
            self.publish()
        self.rows=[row]
        for change in (dict(version="v2"),dict(project_id=uid()),dict(episode="02-01"),dict(lead=uid())):
            with self.assertRaises(ValueError):
                reg.readback(dict(self.spec,**change), self.read)
        with self.assertRaises(ValueError):
            reg.readback(self.spec,self.read,datetime(2099,1,1,tzinfo=timezone.utc))
        self.assertEqual(self.posts,1)

    def test_registration_is_bound_to_actual_consumer(self):
        pin = self.spec["voice_register"] = self.publish()
        self.spec.update(contracts={},library_origin=dict(record_id=pin["comment"],sha256=pin["sha256"],revision="1"))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve()
            for speaker,entry in self.doc["entries"].items():
                data=fe.canonical(dict(entry["material"],speaker=speaker,registry_id=entry["registry_id"],
                                       revision=entry["revision"]))
                (root/speaker).write_bytes(data)
                self.spec["contracts"][speaker]=dict(file=speaker,sha256=fe.digest(data))
            reg.check_release(self.spec,root,self.read)
            self.spec["contracts"]["a"]=self.spec["contracts"]["b"]
            with self.assertRaises(ValueError):
                reg.check_release(self.spec,root,self.read)
            bad=deepcopy(self.doc)
            bad["entries"]["b"]["turns"]=["P001"]
            with self.assertRaises(ValueError):
                reg.validate(self.spec,bad,datetime.now(timezone.utc))

    def test_baseline_cannot_drop_registered_source(self):
        base = first_release.baseline()
        for key in ("catalog_mandate", "catalog_writer", "voice_register", "required_base"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                first_release.check_baseline({k:v for k,v in base.items() if k != key})

    def test_base_references_must_match_the_registered_material(self):
        self.spec["required_base"] = ["a"]
        material = dict(model=voice.BASE_ID, model_revision=voice.BASE_REVISION,
                        contract_sha="a"*64, wav_sha="b"*64, text_sha="c"*64)
        key, rev = reg.identity(self.spec, "a", material)
        self.doc["entries"]["a"].update(material=material,registry_id=key,revision=rev)
        self.spec["catalog_digest"] = fe.digest(fe.canonical(self.doc))
        pin = self.spec["voice_register"] = self.publish()
        self.spec.update(contracts={},base_approvals={},
                         library_origin=dict(record_id=pin["comment"],sha256=pin["sha256"],revision="1"))
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            def save(name, obj):
                raw = fe.canonical(obj)
                (root/name).write_bytes(raw)
                return dict(file=name,sha256=fe.digest(raw))
            for name, entry in self.doc["entries"].items():
                contract = dict(speaker=name,character_id=name,registry_id=entry["registry_id"],
                                revision=entry["revision"])
                self.spec["contracts"][name] = save(name, dict(contract,**entry["material"]))
            proof = dict(material,turns=["P001"])
            self.spec["base_approvals"]["a"] = save("approval", proof)
            reg.check_release(self.spec,root,self.read)
            for change in (dict(turns=["P002"]),dict(wav_sha="f"*64),dict(contract_sha="d"*64)):
                self.spec["base_approvals"]["a"] = save("approval", dict(proof,**change))
                with self.assertRaises(ValueError):
                    reg.check_release(self.spec,root,self.read)

    def test_probe_rejects_tampering_before_import(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root/"fixture").write_bytes(b"ok")
            pin = fe.digest(fe.canonical(dict(fixture=fe.digest(b"ok"))))
            voice_readback.package(root,pin)
            (root/"fixture").write_bytes(b"changed")
            with self.assertRaises(ValueError):
                voice_readback.package(root,pin)
