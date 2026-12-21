import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import unittest.mock
from uuid import UUID

import attachment_scope as scope


def key(i):
    return str(UUID(int=i))


class AttachmentScope(unittest.TestCase):
    def setUp(self):
        self.ctx=dict(id=key(1),agent_id=key(2),workspace_id=key(3),issue_id=key(4),cwd=Path("here"))
        self.policy=dict(daemon=key(10),runtime=key(11),maintainer=key(12))
        self.run=dict(self.ctx,runtime_id=key(11),kind="comment",status="running",trigger_comment_id=key(13))
        self.record=dict(issue=key(4),comment=None,sha256=hashlib.sha256(b"[]").hexdigest())
        self.delegation=dict(agent=key(2),project=key(5),issue=key(4),items={key(6):self.record})
        self.meta=dict(workspace_id=key(3),issue_id=key(4),id=key(6),filename="fixture.json",size_bytes=2)
        self.card=dict(workspace_id=key(3),project_id=key(5),id=key(4),attachments=[self.meta])
        self.msg=dict(id=key(13),issue_id=key(4),revision=1,author_id=key(12),author_type="member")
        self.project=dict(workspace_id=key(3),id=key(5),lead_id=key(7),lead_type="agent")
        self.root=dict(workspace_id=key(3),project_id=key(5),resource_type="local_directory",
                       resource_ref=dict(execution_mode="worktree",daemon_id=key(10)))
        self.records={("issue","runs"):[self.run],("issue","get"):self.card,("project","get"):self.project,
                      ("project","resource"):[self.root],("issue","comment"):[self.msg]}

    def grant(self):
        self.msg["content"]=scope.MARK+json.dumps(self.delegation)
        return scope.grant(self.ctx,self.policy,lambda *args:self.records[args[:2]],key(5),key(6))

    def test_delegation_and_conflicts(self):
        self.assertEqual(self.grant()[1:3],("fixture.json",2))
        for obj,field,value in ((self.run,"agent_id",key(8)),(self.run,"runtime_id",key(9)),
                (self.run,"status","completed"),(self.run,"work_dir","old-root"),
                (self.project,"workspace_id",key(8)),(self.card,"project_id",key(8)),
                (self.meta,"issue_id",key(9)),(self.meta,"size_bytes",scope.LIMIT+1),
                (self.root["resource_ref"],"execution_mode","in_place"),
                (self.delegation,"issue",key(8)),(self.delegation,"agent",key(8)),
                (self.msg,"revision",2),(self.msg,"author_id",key(8)),(self.record,"comment",key(8))):
            with self.subTest(field=field), unittest.mock.patch.dict(obj,{field:value}), self.assertRaises(scope.Stop):
                self.grant()
        self.records["issue","runs"].append(self.run)
        with self.assertRaises(scope.Stop):
            self.grant()

    def test_unsafe_names(self):
        for name in ("../x.csv","x:y.json","C:/x.json",r"..\x.tsv","LPT1.csv","step.py","x.tsv.","NUL.json"):
            with self.subTest(name=name), self.assertRaises(scope.Stop):
                scope.filename(name)

    def test_data_only(self):
        self.assertEqual(scope.parse("x.tsv",b"k\tv\n1\t2\n")[0],1)
        self.assertEqual(scope.parse("x.csv",b"k,v\n1,2\n")[0],1)
        self.assertEqual(scope.parse("x.json",b'[{"x":1}]')[0],1)
        for name,data in (("x.tsv",b"a\ta\n"),("x.csv",b"k,v\n2\n"),("x.json",b'{"k":1,"k":2}'),
                          ("x.json",b"[NaN]"),("x.py",b"print(1)")):
            with self.subTest(name=name),self.assertRaises((scope.Stop, ValueError)):
                scope.parse(name,data)

    def test_no_preview_without_explicit_opt_in(self):
        with self.assertRaises(scope.Stop):
            scope.process(dict(self.ctx,temp=Path("tmp")),key(6),self.grant(),0)

    def test_directory_identity_and_mismatch(self):
        with tempfile.TemporaryDirectory() as folder:
            base=Path(folder).resolve()
            cwd=base/("ws-"+key(3)[-12:])/("case-"+key(1)[-12:])/"worktree"
            cwd.mkdir(parents=True)
            (cwd.parent/".task_owner").write_text(json.dumps(dict(task_id=key(1),workspace_id=key(3))))
            (cwd.parent/".managed_env.json").write_text(json.dumps(dict(managed_by="multica-daemon-managed-env",
                workspace_id=key(3),agent_id=key(2),issue_id=key(4))))
            policy=dict(workspaces=str(base),agent=key(2),workspace=key(3))
            with unittest.mock.patch.dict(scope.os.environ,{"USERPROFILE":str(base),"HOME":str(base)},clear=True):
                self.assertEqual(scope.context(policy,cwd,key(4))["id"],key(1))
                with self.assertRaises(scope.Stop):
                    scope.context(policy,cwd,key(5))
                with self.assertRaises(scope.Stop):
                    scope.context(policy,cwd.parent,key(4))
                scope.os.environ["MULTICA_TASK_ID"]=key(9)
                with self.assertRaises(scope.Stop):
                    scope.context(policy,cwd,key(4))
