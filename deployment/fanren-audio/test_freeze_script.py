import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
from hashlib import sha256

root = Path(__file__).resolve().parent
sys.path[:0] = [str(root), str(root.parents[1]/"authorization")]
import freeze_script as f
original_native = f.native


def uid():
    return str(uuid4())


class Freeze(unittest.TestCase):
    def setUp(self):
        self.actor = a = {k:uid() for k in ("workspace","issue","project","task","agent")}
        self.data = b"fixture"
        self.args = (uid(),uid(),sha256(self.data).hexdigest(),"v2")
        self.team = dict(id=a["project"],workspace_id=a["workspace"],lead_id=a["agent"],lead_type="agent")
        self.card = dict(id=a["issue"],workspace_id=a["workspace"],assignee_id=a["agent"],assignee_type="agent",
                         project_id=a["project"],status_category="in_progress")
        self.meta = dict(comment_id=self.args[0],id=self.args[1],issue_id=a["issue"],workspace_id=a["workspace"],
                         uploader_type="agent",uploader_id=uid(),size_bytes=len(self.data))
        self.rows = [dict(id=self.args[0],type="comment",revision=1,attachments=[self.meta],issue_id=a["issue"],
                          author_id=self.meta["uploader_id"],author_type="agent")]
        self.rules = []
        self.status = "not_registered"
        self.writes = []
        for m in [patch.object(f.guard,"resolve",return_value=(a,"fixture",self.rules)),
                  patch.object(f,"native",side_effect=self.native),
                  patch.object(f.guard,"request",side_effect=self.request),
                  patch.object(f.guard,"authorize",side_effect=self.authorize)]:
            m.start()
            self.addCleanup(m.stop)
        subject, = f.run("plan",*self.args)
        self.execution = f.guard.operation(f.ACTION,subject,a["project"])
        source = uid()
        self.rules.append(dict(id="native_"+source.replace("-",""),executions=[self.execution],action=f.ACTION,
                               authorization_source=source,review_ref=dict(id=uid()),adapter="external_effect",
                               purpose=f.PURPOSE,decision_id=uid()))

    def native(self, actor, token, *args):
        if args[:2] == ("attachment","download"):
            (Path(args[-1])/"test.tsv").write_bytes(self.data)
            return dict(id=args[2])
        if args[:3] == ("issue","comment","add"):
            self.writes.append(args)
            self.rows.append(dict(id=uid(),issue_id=actor["issue"],author_id=actor["agent"],author_type="agent",
                                  source_task_id=actor["task"],content=args[7],revision=1,parent_id=args[5]))
            return {}
        if args[:3] == ("issue","comment","list"):
            self.assertEqual(args[4:],("--thread",self.args[0],"--full"))
            return self.rows
        return {"issue":self.card,"project":self.team}[args[0]]

    def authorize(self, action, execution, nonce, context):
        self.status = "unknown"
        return "fixture",None,dict(mode="report",execution=execution)

    def request(self, token, req):
        if req["mode"] == "report":
            self.status = "writer_returned"
            return dict(status=self.status,execution=self.execution)
        self.assertEqual(req["mode"],"receipt")
        return dict(req,task=self.actor["task"],decision=self.rules[0]["decision_id"],action=f.ACTION,status=self.status)

    def test_freeze_and_receipt(self):
        result = f.run("freeze",*self.args)
        self.assertEqual(self.writes[0][-2:],("--idempotency-key",self.execution))
        self.assertEqual(f.run("receipt",*self.args)["comment"],result["comment"])
        self.assertEqual(f.run("freeze",*self.args)["comment"],result["comment"])
        self.assertEqual(len(self.writes),1)
        self.rows[-1]["revision"] = 2
        with self.assertRaises(PermissionError):
            f.run("receipt",*self.args)

    def test_reader_rejects_replaced_source_or_manifest(self):
        import role_reader
        p = dict(directory="ep",episode="ep",version="v1",native_sha256="0"*64,
                 source_sha256="1"*64,freeze_sha256="2"*64)
        base = dict(issue_id=self.actor["issue"],episode="ep",text_version="v1",
                    source_sha256=p["source_sha256"],freeze_sha256=p["freeze_sha256"],
                    model_loaded=False,wav_written=False)
        for field in ("source_sha256","freeze_sha256"):
            for idx in (0,1):
                items = [base.copy(),base.copy()]
                items[idx][field] = "3"*64
                with patch.object(role_reader,"check",return_value=items[0]), patch.object(
                        role_reader,"read_index",return_value=items[1]), self.assertRaisesRegex(ValueError,"changed freeze"):
                    role_reader.inspect(self.actor["issue"],p,{})

    def test_cli_path_required(self):
        actor = self.actor
        with patch.dict(f.os.environ, MULTICA_CLI_PATH="multica"), patch.object(f.guard, "native_identity", return_value=(actor["task"],"fixture")):
            with self.assertRaises(PermissionError):
                original_native(actor,"fixture","issue","get",actor["issue"])

    def test_distinct_attachment_thread(self):
        original = uid()
        self.meta["comment_id"] = original
        source = dict(self.rows[0],id=original)
        self.rows[0]["attachments"] = []
        def branch(actor, token, *args):
            if args[:3] == ("issue","comment","list") and args[5] == original:
                return [source]
            return self.native(actor,token,*args)
        with patch.object(f,"native",side_effect=branch):
            plan, = f.run("plan",*self.args,attachment_comment=original)
            self.assertEqual(plan["resource"],self.meta["id"])

    def test_foreign_or_changed(self):
        for obj, field in [(self.team,"lead_id"),(self.card,"project_id"),(self.meta,"comment_id"),
                           (self.meta,"uploader_id"),(self.rules[0],"purpose")]:
            with patch.dict(obj,{field:uid()}), self.assertRaises(PermissionError):
                f.run("freeze",*self.args)
        self.data = b"changed"
        with self.assertRaises(PermissionError):
            f.run("freeze",*self.args)
        self.assertFalse(self.writes)

    def test_unknown_or_revoked(self):
        self.status = "unknown"
        self.assertEqual(f.run("freeze",*self.args)["guard_status"],"unknown")
        self.status = "not_registered"
        with patch.object(f.guard,"authorize",side_effect=PermissionError()), self.assertRaises(PermissionError):
            f.run("freeze",*self.args)
        self.assertFalse(self.writes)


if __name__ == "__main__":
    unittest.main()
