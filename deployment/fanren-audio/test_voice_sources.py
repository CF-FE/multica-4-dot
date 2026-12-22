from copy import deepcopy
from contextlib import ExitStack
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import first_release
import first_guard
import first_division
import first_cast
import voice_catalog
import voice_inputs
import voice_sources as source
from first_episode import digest, canonical


class SourceTest(unittest.TestCase):
    def setUp(self):
        self.spec = first_release.baseline()
        self.spec.update(self.spec["roles_binding"])
        self.rule = source.policy(self.spec,self.spec["issue_id"])
        self.doc = {"sources":{}}
        self.cards, self.rows, self.runs, self.files = {}, {}, {}, {}
        for key, pin in self.rule["checks"].items():
            issue = pin["issue_id"]
            card = self.cards.setdefault(issue, dict(id=issue, project_id=self.spec["project_id"],
                     workspace_id=self.spec["workspace_id"], attachments=[]))
            attachment = pin["kind"] == "attachment"
            comment = pin["comment_id"] if attachment else key
            raw = ("fixture-"+comment).encode()
            row = dict(id=comment,issue_id=issue,content=raw.decode(),revision=1,parent_id=pin["parent_id"],
                       author_type=pin.get("author_type",pin.get("uploader_type")),
                       author_id=pin.get("author_id",pin.get("uploader_id")),source_task_id=pin["source_task_id"])
            self.rows.setdefault(issue,{})[comment] = row
            if attachment:
                pin["parent_sha256"] = digest(raw)
                raw = self.files[key] = key.encode()
                pin["size_bytes"] = len(raw)
                card["attachments"].append(dict(pin,id=key,workspace_id=card["workspace_id"]))
            self.doc["sources"][key] = digest(raw)
            if row["author_type"] == "agent":
                origin = pin["source_issue"]
                self.runs.setdefault(origin,{})[row["source_task_id"]] = dict(id=row["source_task_id"],
                        issue_id=origin,status="completed",agent_id=row["author_id"])
        for issue, rows in self.rows.items():
            for row in list(rows.values()):
                if row["parent_id"] and row["parent_id"] not in rows:
                    rows[row["parent_id"]] = dict(id=row["parent_id"], issue_id=issue, revision=1,
                                                  parent_id=None, content="root")
        self.omit = None

    def read(self,*args):
        if args[1]=="get":
            return self.cards[args[2]]
        if args[1]=="runs":
            return list(self.runs[args[2]].values())
        rows = list(self.rows[args[3]].values())
        if "--roots-only" in args:
            return [dict(r,reply_count=sum(c["parent_id"]==r["id"] for c in rows))
                    for r in rows if r["parent_id"] is None]
        if "--thread" in args:
            return [r for r in rows if r["id"] == args[5]]
        return [r for r in rows if r["id"] != self.omit]

    def audit(self):
        return source.audit(self.spec,self.rule,self.doc,self.read,lambda _,k,item:self.files[k])

    def test_real_policy_cannot_be_removed_by_candidate(self):
        for key in ("voice_register","catalog_writer","catalog_mandate","lead","version","project_id"):
            candidate = deepcopy(self.spec)
            del candidate[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                voice_catalog.check_release(candidate,None,None)
        with self.assertRaises(ValueError):
            source.policy(dict(self.spec,issue_id=str(uuid4())),self.spec["issue_id"])

    def test_each_source_reread_and_withdrawal(self):
        self.assertEqual(self.audit(),13)
        for k,pin in self.rule["checks"].items():
            issue = pin["issue_id"]
            rows = self.rows[issue]
            cid = pin.get("comment_id",k)
            for changes in (dict(content="changed"),dict(revision=2),dict(deleted_at="now"),
                            dict(revoked=True),dict(conflict=True),dict(author_id=str(uuid4()))):
                with self.subTest(key=k,change=changes), patch.dict(rows[cid],changes), self.assertRaises(ValueError):
                    self.audit()
            with patch.dict(rows), self.assertRaises(ValueError):
                del rows[cid]
                self.audit()
            with patch.dict(rows[cid]), self.assertRaises(KeyError):
                del rows[cid]["revision"]
                self.audit()
            stop = dict(id=str(uuid4()),issue_id=issue,content=source.STOP+k,parent_id=None,revision=1)
            with patch.dict(rows,stop=stop), self.assertRaisesRegex(ValueError, "source stop"):
                self.audit()
            if k in self.files:
                with patch.dict(self.files,{k:b"!"*len(self.files[k])}), self.assertRaises(ValueError):
                    self.audit()
                card = self.cards[issue]
                items = card["attachments"]
                for changed in ([i for i in items if i["id"]!=k],items+[next(i for i in items if i["id"]==k)]):
                    with patch.dict(card,attachments=changed), self.assertRaises(ValueError):
                        self.audit()
                with patch.dict(next(i for i in items if i["id"]==k),revoked_at="now"), self.assertRaises(ValueError):
                    self.audit()
        self.assertEqual(self.audit(),13)

    def test_cross_thread_stop_on_assembly_and_live(self):
        # Exercise the real dispatch and assembly call sites, stubbing only unrelated
        # prerequisites and media. A thread-only query cannot see this sibling reply.
        key, pin = next((k,p) for k,p in self.rule["checks"].items()
                        if p["issue_id"] not in (self.spec["issue_id"],self.spec["catalog_mandate"]["issue"]))
        external = pin["issue_id"]
        root, reply = str(uuid4()), str(uuid4())
        rows = self.rows[external]
        rows[root] = dict(id=root, issue_id=external, parent_id=None, revision=1, content="unrelated")
        rows[reply] = dict(id=reply, issue_id=external, parent_id=root, revision=1, content="ordinary reply")
        spec = dict(self.spec,enabled=True,issue_number=179,reviewer=str(uuid4()))
        issue = spec["issue_id"]
        dispatch, run = str(uuid4()), str(uuid4())
        coords = dict(issue_id=issue,run_id=run,owner_id=spec["writer"])
        self.rows[issue][dispatch] = dict(id=dispatch,issue_id=issue,parent_id=None,revision=1,
            author_type="agent", author_id=spec["writer"],source_task_id=run,
            content="/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(coords,sort_keys=True))
        obj = SimpleNamespace(spec=spec,root=Path("."),folder=Path("."),read=self.read,check_actor=Mock(),retry=0,
                              binding=dict(issue_id=issue),execution=dict(dispatch_id=dispatch,run_id=run),
                              profile=dict(pilot_slots=[]),group={},slot="test",clock=lambda:datetime.now(timezone.utc))
        card = dict(identifier="CLOU-179",assignee_type="agent",assignee_id=spec["writer"],
                    status="in_progress",blocked_count=0)
        audit = source.audit
        with ExitStack() as stack:
            for module, name, value in (
                (first_guard,"confirm",None),
                (first_cast,"work_root",obj.root),
                (first_division,"authorized",None),
                (voice_inputs,"check_release",None),
                (first_cast,"attest",None),(first_cast,"current_project",card),
                (first_cast,"shared_window","checked"),(first_cast,"prerequisites",[]),
                (first_release,"compile_profile",(None,None,{n:{"base":1} for n in spec["required_base"]})),
                (voice_catalog,"mandate",None),(voice_catalog,"resolve",self.doc),
                (voice_catalog,"check_inputs",None),(source,"policy",self.rule)):
                stack.enter_context(patch.object(module,name,return_value=value))
            check = stack.enter_context(patch.object(source,"audit",side_effect=lambda s,r,d,read:
                audit(s,r,d,read,lambda _,k,item:self.files[k])))
            tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            data = canonical(spec)
            path = tmp/"spec.json"
            path.write_bytes(data)
            def assemble():
                return first_release.assemble(path,digest(data),tmp,{k:b"test" for k in first_release.SHARED},self.read)
            for gate in (assemble,lambda:first_cast.EpisodeCast.live(obj)):
                check.reset_mock()
                self.assertTrue(gate())
                check.assert_called_once()
                with patch.dict(rows[reply],content=source.STOP+key), self.assertRaisesRegex(ValueError,"source stop"):
                    gate()
                with patch.object(self,"omit",reply), self.assertRaisesRegex(ValueError,"incomplete stop"):
                    gate()
                with patch.dict(rows[reply],content=source.STOP,content_truncated=True), self.assertRaises(ValueError):
                    gate()
                self.assertTrue(gate())

    def test_wrong_run_and_missing_pin(self):
        first = next(iter(next(iter(self.runs.values())).values()))
        with patch.dict(first,status="running"), self.assertRaises(ValueError):
            self.audit()
        self.doc["sources"].popitem()
        with self.assertRaises(ValueError):
            self.audit()
