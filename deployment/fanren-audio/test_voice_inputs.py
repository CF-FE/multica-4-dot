"""Isolated fixtures. No machine identity, Guard calls, shared folders or real material."""
import tempfile
import os
from pathlib import Path
import unittest
from unittest.mock import patch
from uuid import uuid4

from first_episode import canonical, digest, load
import first_inputs
import first_release
import voice_inputs as vi


def new():
    return str(uuid4())


class InputTest(unittest.TestCase):
    def setUp(self):
        self.spec=s=first_release.baseline()
        s["valid_until"]="2099-01-03T03:41:00Z"
        s.update(s["roles_binding"])
        self.parent=s["catalog_mandate"]["issue"]
        self.task=new()
        self.run=dict(id=self.task,kind="direct",workspace_id=s["workspace_id"],issue_id=self.parent,
                      agent_id=s["lead"],status="running",started_at="2026-12-21T10:00:00Z")
        self.rows={issue:[dict(id=new(),issue_id=issue,parent_id=None,content="other",revision=1)]
                   for issue in (self.parent,s["issue_id"])}
        self.writer=s["catalog_writer"]
        self.register=s["voice_register"]["sha256"]
        self.doc=dict(valid_until=s["valid_until"],entries={str(i):dict(registry_id=new(),revision=new(),turns=[f"P{i:03d}"])
                               for i in range(1,12)})
        self.enterContext(patch.object(vi,"inspect",return_value=self.doc))
        self.tmp=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(Path,"home",return_value=self.tmp))
        (self.tmp/".multica/integrations").mkdir(mode=0o700,parents=True)
        self.folder=self.tmp/"original"
        self.folder.mkdir(mode=0o700)
        for field in vi.FIELDS:
            data=field.encode()
            s[field]["sha256"]=digest(data)
            (self.folder/s[field]["file"]).write_bytes(data)
        self.posts=0

    def read(self,*args):
        if args[:2]==("issue","runs"):
            return [self.run]
        if args[:2]==("issue","get"):
            return dict(assignee_type="agent",assignee_id=self.spec["lead"],status="in_progress")
        if args[0]=="user":
            return dict(id=self.writer)
        rows=self.rows[args[3]]
        return [dict(r,reply_count=0)for r in rows] if "--roots-only" in args else rows

    def post(self,*args):
        self.posts+=1
        row=dict(id=new(),content=args[args.index("--content")+1],author_type="agent",
                 issue_id=self.parent,revision=1,parent_id=None,source_task_id=self.task,
                 author_id=self.spec["lead"],created_at="2026-12-21T10:00:01Z")
        self.rows[self.parent].append(row)
        return row

    def issue(self):
        return vi.issue(self.spec,self.read,self.post,self.task,self.register)

    def complete(self):
        self.run.update(status="completed",completed_at="2026-12-21T10:00:02Z")
        return vi.confirmed(self.spec,self.doc,self.read)

    def test_lost_ack_does_not_reissue(self):
        def lost(*args):
            self.post(*args)
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            vi.issue(self.spec,self.read,lost,self.task,self.register)
        with self.assertRaises(ValueError):
            self.issue()
        pin,ids=self.complete()
        self.assertEqual(len(set(ids.values())),11)
        self.assertEqual(self.issue()["comment"],pin["comment"])
        self.assertEqual(self.posts,1)

    def test_bound_issuer_and_immutable_scope(self):
        for change in (dict(kind="comment"),dict(agent_id=new()),dict(issue_id=new()),dict(status="failed")):
            with patch.dict(self.run,change), self.assertRaises(ValueError):
                self.issue()
        self.assertEqual(self.posts,0)
        self.issue()
        self.complete()
        row=self.rows[self.parent][-1]
        for change in (dict(revision=2),dict(author_type="member"),dict(author_id=new()),
                       dict(source_task_id=new()),dict(deleted_at="now"),dict(content=row["content"]+" ")):
            with patch.dict(row,change), self.assertRaises(ValueError):
                self.complete()
        with patch.dict(self.spec,catalog_writer=new()), self.assertRaises(ValueError):
            self.complete()
        with patch.dict(self.doc["entries"]["2"],turns=["P001"]), self.assertRaises(ValueError):
            self.complete()
        self.rows[self.parent].append(dict(row,id=new()))
        with self.assertRaises(ValueError):
            self.complete()

    def test_consumer_rejects_swap_wrong_pin_missing_contract_and_stop(self):
        self.issue()
        pin,ids=self.complete()
        contracts={}
        spec=dict(self.spec,input_approval=pin,contracts=contracts)
        def put(name,aid):
            data=canonical(dict(speaker=name,approval_id=aid))
            f=self.folder/(name+".json")
            f.write_bytes(data)
            contracts[name]=dict(file=f.name,sha256=digest(data))
        for name,aid in ids.items():
            put(name,aid)
        def check():
            vi.check_release(spec,self.folder,self.doc,self.read)
        check()
        with patch.dict(spec,input_approval={}),self.assertRaises(ValueError):
            check()
        with patch.dict(contracts),self.assertRaises((KeyError,ValueError)):
            del contracts["2"]
            check()
        put("1",ids["2"])
        with self.assertRaises(ValueError):
            check()
        put("1",ids["1"])
        for issue,rows in self.rows.items():
            for value in (pin["comment"],ids["1"],spec["resource_mandate"]["comment"]):
                rows.append(dict(id=new(),issue_id=issue,content=vi.sources.STOP+value,
                                 revision=1,parent_id=None))
                with self.assertRaisesRegex(ValueError,"source stop"):
                    check()
                rows.pop()

    def test_narrower_release_only(self):
        self.issue()
        pin,ids=self.complete()
        with patch.object(vi,"datetime",wraps=vi.datetime) as dt:
            from datetime import datetime
            dt.now.return_value=datetime.fromisoformat("2026-12-28T00:00:00Z")
            with patch.dict(self.spec,valid_until="2026-12-30T00:00:00Z"):
                self.assertEqual(self.complete(),(pin,ids))
            with patch.dict(self.spec,valid_until="2099-01-04T00:00:00Z"),self.assertRaises(ValueError):
                self.complete()

    @unittest.skipUnless(os.name=="posix","Mac-only input landing")
    def test_stage_once_and_reconcile(self):
        def prepare(*args):
            return dict(entries={name:{}for name in self.doc["entries"]},execution_permitted=False)
        self.enterContext(patch.object(first_inputs,"prepare",side_effect=prepare))
        self.issue()
        pin,ids=self.complete()
        with patch.object(self,"writer",new()),self.assertRaises(ValueError):
            vi.stage(self.spec,self.folder,self.read)
        r=vi.stage(self.spec,self.folder,self.read)
        dst=self.tmp/".multica/integrations"/r["directory"]
        batch=dst/"input-batch.json"
        self.assertEqual(load(batch.read_bytes())["entries"]["2"]["approval_id"],ids["2"])
        self.assertFalse(load(batch.read_bytes())["execution_permitted"])
        self.assertEqual(vi.stage(self.spec,dst,self.read,verify=True),r)
        self.assertEqual(vi.stage(self.spec,self.folder,self.read),r)
        batch.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            vi.stage(self.spec,self.folder,self.read)
        self.assertEqual(batch.read_bytes(),b"changed")
        with self.assertRaises(ValueError):
            vi.stage(self.spec,self.folder,self.read,verify=True)
        link=self.tmp/"link"
        link.symlink_to(self.folder)
        with self.assertRaises(ValueError):
            vi.stage(self.spec,link,self.read)
