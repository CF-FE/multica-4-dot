import json
from pathlib import Path
import subprocess
import sys
import unittest
from uuid import UUID

TOOL = Path(__file__).resolve().parents[1] / "skills/workspace-coordination/scripts/project_index.py"
WS, PROJECT, ISSUE, OTHER = (str(UUID(int=n)) for n in range(1, 5))
PIN = "d"*64
SECRET = "do-not-echo"*15000
ROW = dict(id=OTHER, parent_issue_id=ISSUE, workspace_id=WS, project_id=PROJECT,
           status="in_progress", description=SECRET, metadata={"body": SECRET})


class Index(unittest.TestCase):
    def check(self, data, *opts, fail=False):
        raw = json.dumps(data).encode() if not isinstance(data, bytes) else data
        r = subprocess.run([sys.executable, "-IB", str(TOOL), "copies" if opts else "children",
                            WS, PROJECT, ISSUE, *opts], input=raw, capture_output=True)
        self.assertNotIn(b"do-not-echo", r.stdout+r.stderr)
        self.assertEqual(bool(r.returncode), fail)
        if fail:
            self.assertFalse(r.stdout)
        else:
            return json.loads(r.stdout)

    def test_no_nested_text(self):
        for staged in (True, False):
            doc = dict(total=1, stages=[dict(issues=[ROW], description=SECRET)] if staged else [],
                       unstaged=[] if staged else [ROW])
            self.assertEqual(self.check(doc),dict(parent=ISSUE,children={OTHER:"in_progress"}))

    def test_invalid_incomplete_or_oversize(self):
        for edit in (dict(parent_issue_id=OTHER),dict(project_id=OTHER),dict(status=SECRET)):
            self.check(dict(total=1,stages=[],unstaged=[{**ROW,**edit}]),fail=True)
        self.check(dict(total=2,stages=[],unstaged=[ROW]),fail=True)
        rows = [dict(ROW,id=str(UUID(int=i))) for i in range(10,60)]
        self.check(dict(total=50,stages=[],unstaged=rows),fail=True)
        for r in rows:
            r.pop("description")
            r.pop("metadata")
        self.check(dict(total=50,stages=[],unstaged=rows),fail=True)
        self.check(b'{"total":0,"total":0,"unstaged":[],"stages":[]}',fail=True)

    def test_copies_are_only_hints(self):
        row = dict(id=OTHER,issue_id=ISSUE,workspace_id=WS,filename=SECRET,size_bytes=8)
        doc = dict(workspace_id=WS,project_id=PROJECT,id=ISSUE,attachments=[row])
        opts = ("--sha256", PIN, "--size", "8")
        for digest, expect in ((None,"size_hints"),(PIN,"digest_hints"),("a"*64,None)):
            row["sha256"] = digest
            result = self.check(doc,*opts)
            self.assertFalse(result["bytes_verified"])
            self.assertEqual(result["size_hints"]+result["digest_hints"], [OTHER] if expect else [])
            if expect:
                self.assertEqual(result[expect],[OTHER])
        for edit in (dict(issue_id=OTHER),dict(sha256=PIN,size_bytes=7),dict(sha256="a"*8)):
            self.check(dict(doc,attachments=[dict(row,**edit)]),*opts,fail=True)
