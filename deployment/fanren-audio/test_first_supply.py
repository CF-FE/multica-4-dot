"""Synthetic eligibility boundaries. No custody or recording privileges."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import sys

import first_division as split
import first_direction as direction
from first_episode import canonical, digest, compile_profile
import first_reference
import first_supply as supply
from role_source import source_slot


class Supply(TestCase):
    def test_mandate_stop_from_either_card(self):
        parent = str(uuid4())
        spec = dict(issue_id=split.ISSUE,freeze_issue=parent,lead=str(uuid4()),catalog_writer=str(uuid4()))
        basis = {split.QUESTION:("agent","lead",digest(b"ask")),split.REPLY:("member","catalog_writer",digest(b"answer"))}
        rows = {parent:[dict(id=k,author_type=kind,author_id=spec[who],issue_id=parent,revision=1,
                        parent_id=None if k==split.QUESTION else split.QUESTION,
                        content="ask" if k==split.QUESTION else "answer") for k,(kind,who,_) in basis.items()],
                split.ISSUE:[dict(id=str(uuid4()),issue_id=split.ISSUE,revision=1,parent_id=None,content="ok")]}
        def read(*a):
            data=rows[a[3]]
            return [dict(r,reply_count=sum(c["parent_id"]==r["id"] for c in data)) for r in data
                    if not r["parent_id"]] if "--roots-only" in a else data
        with patch.dict(split.BASIS,basis,clear=True):
            split.authorized(spec,read)
            for issue in rows:
                for key in basis:
                    rows[issue].append(dict(id=str(uuid4()),issue_id=issue,revision=1,parent_id=None,
                                            content=split.voice_sources.STOP+key))
                    with self.assertRaises(ValueError):
                        split.authorized(spec,read)
                    rows[issue].pop()

    def test_no_partial_or_duplicate_supply(self):
        with TemporaryDirectory() as tmp:
            target=Path(tmp).resolve()/"batch"
            supply.immutable(target,{"one.json":b"test"})
            try:
                with self.assertRaises(FileExistsError):
                    supply.immutable(target,{"one.json":b"replacement"})
                with self.assertRaises(ValueError):
                    supply.verify(target,{"absent":digest(b"test")})
                with self.assertRaises(ValueError):
                    supply.verify(target,{"one.json":digest(b"replacement")})
            finally:
                target.chmod(0o700)
                (target/"one.json").chmod(0o600)

    def test_wrong_extract_and_inactive_spec(self):
        with self.assertRaises(ValueError):
            supply.bind_local({},b"x",b"y")
        with self.assertRaises(ValueError):
            first_reference.verify_custody(dict(episode_scope=dict(issue_id=str(uuid4()))),b"",b"")
        with self.assertRaises(ValueError):
            compile_profile(dict(enabled=False),Path("."))

    def test_fixed_projection(self):
        here=Path(__file__).resolve().parent
        pace=here if (here/"audio_pace_policy.py").exists() else here.parents[2]/"fanren-work/scripts"
        text="甲"*73+"，"*9+"。"+"乙"*80+"，"*11+"。"
        row=dict(spoken_text=text,speaker="fixture",performance="轻声")
        rule=dict(split.RULE,sha256=digest(text.encode()),hashes=[digest(s.encode()) for s in (text[:83],text[83:])])
        parent=source_slot("019",row,0,len(text))
        contract=dict(character_id="NARRATOR",speaker=row["speaker"],model="test",model_revision="v1",
                      language="Chinese",seed=1,preset="base_fixed_reference",generation=dict(max_new_tokens=480))
        ctx=direction.context((here/"project-policy.json").read_bytes())
        def build(r):
            return split.build(r,row,contract,ctx,parent,"a"*64,"b"*64)
        with patch.object(sys,"path",[str(pace),*sys.path]):
            d=build(rule)
            self.assertEqual(list(d["parts"]),["T019_000_083","T019_083_175"])
            for changed in (split.RULE,dict(rule,cuts=[0,82,175]),dict(rule,bytes=[0,248,525]),
                            dict(rule,caps=[405,442]),dict(rule,hashes=rule["hashes"][::-1])):
                with self.assertRaises(ValueError):
                    build(changed)
        group=dict(targets={parent["id"]:parent["sha256"]},first="a",representative="b")
        spec=dict(issue_id=split.ISSUE,count=58,limits=dict(first=59,calls=59,claims=59,gpu_seconds=10620),
                  segments=dict(approval=split.REPLY,projection=d["projection"]))
        split.check(spec,d,[],{"NARRATOR":group})
        for bad in (dict(spec,segments={}),dict(spec,limits=dict(spec["limits"],first=58))):
            with self.assertRaises(ValueError):
                split.check(bad,d,[],{"NARRATOR":group})
        with self.assertRaises(ValueError):
            split.check(spec,d,[parent["id"]],{"NARRATOR":group})

    def test_receiver_rejects_replays_and_extra_inputs_before_custody(self):
        from unittest.mock import Mock
        supplied = {"NARRATOR.wav":b"ok"}
        open_pair=Mock(side_effect=AssertionError("not allowed"))
        with TemporaryDirectory() as tmp, patch.object(supply,"input_spec",return_value={}), \
                patch.object(supply,"shipment",return_value={"NARRATOR.wav":digest(b"ok")}), \
                patch.object(supply,"build_narrator",return_value=b"version"), \
                patch.object(supply,"local_record",return_value={}), \
                patch.object(supply,"HAN",digest(canonical({}))):
            root=Path(tmp).resolve()
            for bad in ({},dict(supplied,private=b"bad"),{"NARRATOR.wav":b"wrong"}):
                with self.assertRaises(ValueError):
                    supply.receive(root/"x",{},bad,"test",open_pair,Mock())
            self.assertFalse((root/"x").exists())
            with self.assertRaises(FileExistsError):
                supply.receive(root,{},supplied,"test",open_pair,Mock())
            with self.assertRaises(PermissionError):
                supply.receive(root/"x",{},supplied,"test",open_pair,Mock(side_effect=PermissionError))
            open_pair.assert_not_called()

    def test_custody_registration_cannot_be_replaced(self):
        with self.assertRaises(ValueError):
            supply.compare_release({},{"execution_permitted":True})
        spec=dict(supply.first_release.baseline(),enabled=True,issue_number=179)
        with self.assertRaises((KeyError,ValueError)):
            supply.verify_publisher(spec,Path("."),None)

    def test_delivery_stop_or_changed_ancestry_blocks_worker(self):
        parent=str(uuid4())
        spec=dict(freeze_issue=parent,issue_id=split.ISSUE,lead=str(uuid4()),
                  catalog_writer=str(uuid4()),enabled=True,supply_receipt=split.DELIVERY)
        keys=[split.QUESTION,split.REPLY,split.ACCEPT,split.DELIVERY]
        rows=[]
        for i,k in enumerate(keys):
            rows.append(dict(id=k,parent_id=keys[i-1] if i else None,issue_id=parent,
                             content=k,revision=1,author_type="member" if i%2 else "agent",
                             author_id=spec["catalog_writer" if i%2 else "lead"]))
        data={parent:rows,split.ISSUE:[dict(id=str(uuid4()),issue_id=split.ISSUE,revision=1,parent_id=None,content="ok")]}
        def read(*args):
            r=data[args[3]]
            return [dict(r[0],reply_count=len(r)-1)] if "--roots-only" in args else r
        pins={r["id"]:(r["author_type"],"lead" if i==0 else "catalog_writer",digest(r["content"].encode()))
              for i,r in enumerate(rows[:2])}
        with patch.dict(split.BASIS,pins,clear=True),patch.object(split,"ACCEPT_SHA",digest(split.ACCEPT.encode())), \
                patch.object(split,"DELIVERY_SHA",digest(split.DELIVERY.encode())):
            split.authorized(spec,read)
            for i in (2,3):
                with patch.dict(rows[i],revision=2), self.assertRaises(ValueError):
                    split.authorized(spec,read)
                with patch.dict(data[split.ISSUE][0],content=split.voice_sources.STOP+keys[i]),self.assertRaises(ValueError):
                    split.authorized(spec,read)
            with patch.dict(spec,supply_receipt="other"),self.assertRaises(ValueError):
                split.authorized(spec,read)
