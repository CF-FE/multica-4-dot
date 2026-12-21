import json
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import attachment_scope as s
from attachment_checks import compare
import test_attachment_scope as fixture


class Tables(unittest.TestCase):
    def check(self, a, b):
        return compare("p", {"profile":"rows-v1", "key":"id"}, {"a.json":json.dumps(a).encode(), **b})

    def test_rows(self):
        left = [dict(id="B",x="2"), dict(id="A",x="1")]
        self.assertTrue(self.check(left, {"b.tsv":b"x\tid\n1\tA\n2\tB\n"})["equal"])
        self.assertFalse(self.check(left, {"b.csv":b"id,x\nB,2\nC,1\n"})["equal"])
        right = [dict(id="A",x=True), dict(id="C",x="2")]
        result = self.check([dict(id="A",x=1), left[0]], {"b.json":json.dumps(right).encode()})
        self.assertEqual([result[k] for k in ("matched_keys","left_only","right_only","changed_rows","changed_cells")], [1]*5)
        self.assertNotIn("True", str(result))
        for bad in ([], left*2, [dict(id="",x=1)], [dict(id="A",y=1)], [left[0],dict(id="A")]):
            with self.assertRaises(s.Stop):
                self.check(bad, {"b.csv":b"id,x\nB,2\n"})

    def test_after_preview_and_bounded_output(self):
        data = [dict(id=str(i),x="secret" * 20) for i in range(1000)]
        b = [dict(row) for row in data]
        for row in b[-12:]:
            row["x"] = "other"
        result = self.check(data, {"b.json":json.dumps(b).encode()})
        self.assertEqual(result["changed_rows"], 12)
        self.assertEqual(result["examples"], [[i,i] for i in range(989,994)])
        self.assertNotIn("secret", str(result))

    def test_audit_binding(self):
        f = fixture.AttachmentScope()
        f.setUp()
        key = fixture.key
        f.record["preview"] = True
        f.card["attachments"].append(dict(f.meta, id=key(8), filename="other.json"))
        f.delegation["items"][key(8)] = dict(f.record)
        f.delegation["audit"] = dict(profile="rows-v1",key="id")

        def get():
            f.grant()
            return s.audit_plan(f.ctx, f.policy, lambda *args:f.records[args[:2]], key(5))
        plan = get()
        self.assertEqual(len(plan[2]), 2)
        for obj, changes in ((f.record,dict(preview=False)), (f.delegation,dict(audit=None)),
                             (f.delegation["audit"],dict(script="x")), (f.delegation["audit"],dict(profile="other")),
                             (f.meta,dict(filename="OTHER.json")), (f.meta,dict(size_bytes=s.LIMIT))):
            with patch.dict(obj,changes), self.assertRaises(s.Stop):
                get()

    def test_edited_grant_no_receipt(self):
        args = SimpleNamespace(project="p",issue="i",attachment="audit",offset=None)
        ctx = {"cwd":s.Path.cwd()}
        with patch.object(s, "audit_plan", side_effect=["a","b"]), patch.object(s,"audit_batch",return_value={}), \
                self.assertRaisesRegex(s.Stop,"changed_binding"):
            s.run_audit(ctx, {}, None, args, "temp")

    def test_bound_comment_pages_are_small_and_never_open_attachments(self):
        f = fixture.AttachmentScope()
        f.setUp()
        k = fixture.key
        text = ("多行\n" + chr(0x1f4c3)) * 2500
        record = dict(issue=k(4),thread=True,revision=1,sha256=s.sha(text.encode()))
        f.delegation["items"] = {k(6):record}
        source = dict(f.msg,id=k(6),content=text)
        args = SimpleNamespace(project=k(5),issue=k(4),comment=k(6),attachment="comment",offset=0)
        previous = dict(f.run,id=k(31),trigger_comment_id=k(32),status="completed",work_dir="other")
        f.records["issue","runs"].append(previous)

        def read(*parts):
            f.msg["content"] = "COMMENTS/1 "+json.dumps(f.delegation)
            if parts[:2] == ("issue","comment"):
                self.assertIn("--thread",parts)
                return [source, f.msg]
            return f.records[parts[:2]]

        def page():
            with patch.object(s,"context",return_value=f.ctx):
                return s.comment_page(f.ctx,f.policy,read,args,"0"*64)
        parts = []
        while args.offset is not None:
            receipt = page()
            self.assertLessEqual(len(json.dumps(receipt,separators=(",",":"))),2800)
            parts.append(receipt["page"])
            args.offset = receipt["next_offset"]
        self.assertEqual("".join(parts),text)
        args.offset = 0
        for obj, changes in ((previous,dict(trigger_comment_id=k(13))), (previous,dict(work_dir="here")),
                             (previous,dict(status="running")), (record,dict(thread=False)),
                             (record,dict(revision=2)),(source,dict(content=text+"!")),
                             (source,dict(content_truncated=True))):
            with patch.dict(obj,changes), self.assertRaises(s.Stop):
                page()
        with self.assertRaises(s.Stop):
            s.grant(f.ctx,f.policy,read,k(5),k(6))

    def test_review_never_approves(self):
        ctx = dict(cwd=s.Path("here"),id="run",agent_id="agent",issue_id="issue")
        args = SimpleNamespace(project="p",issue="issue")
        with patch.object(s, "audit_plan",return_value=()), patch.object(s,"context",return_value=ctx), \
                patch.object(s,"audit_batch",return_value=dict(temp_sha256="tmp")):
            result = s.run_audit(ctx, {}, None, args, "tmp")
            self.assertEqual(result["decision"],"review_required")
