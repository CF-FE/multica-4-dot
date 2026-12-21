from contextlib import chdir
import json
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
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
        self.workspace = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(chdir(self.workspace))
        self.marker = self.workspace/".multica"/"daemon_task_context.json"
        self.marker.parent.mkdir()
        self.marker.write_text(json.dumps(dict(managed_by="multica-daemon-task",
                                               issue_id=a["issue"],agent_id=a["agent"])))
        self.data = b"fixture"
        self.args = (uid(),uid(),sha256(self.data).hexdigest(),"v2")
        self.team = dict(id=a["project"],workspace_id=a["workspace"],lead_id=a["agent"],lead_type="agent")
        self.card = dict(id=a["issue"],workspace_id=a["workspace"],assignee_id=a["agent"],assignee_type="agent",
                         project_id=a["project"],status_category="in_progress")
        self.meta = dict(comment_id=self.args[0],id=self.args[1],issue_id=a["issue"],workspace_id=a["workspace"],
                         uploader_type="agent",uploader_id=uid(),size_bytes=len(self.data),filename="test.tsv")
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
        self.live = dict(id=a["task"],kind="direct",agent_id=a["agent"],issue_id=a["issue"],
                         workspace_id=a["workspace"],status="running")
        self.question = dict(action=f.ACTION,agent=a["agent"],issue=a["issue"],workspace=a["workspace"],
                             project=a["project"],subjects=[subject],executions=[self.execution],max_uses=1,
                             candidate=sha256(f.guard.canonical([self.execution])).hexdigest(),purpose=f.PURPOSE)
        self.root = uid()
        source = uid()
        self.rules.append(dict(id="native_"+source.replace("-",""),executions=[self.execution],action=f.ACTION,
                               authorization_source=source,review_ref=dict(id=uid()),adapter="external_effect",
                               purpose=f.PURPOSE,decision_id=uid()))

    def native(self, actor, token, *args):
        if args[:2] == ("issue","runs"):
            return [self.live]
        if args[:3] == ("issue","comment","list") and args[4:]==("--full",):
            return self.rows + [dict(id=self.rules[0]["authorization_source"],issue_id=actor["issue"],
                                    author_type="member",parent_id=self.root),dict(id=self.root,issue_id=actor["issue"],
                                    content="是否同意以下限定授权？\nAUTHZ-REQUEST/1 "+json.dumps(self.question))]
        if args[:2] == ("attachment","download"):
            folder = Path(args[-1])
            self.assertEqual(folder.parent,self.workspace)
            self.assertTrue(folder.name.startswith(".freeze-"+actor["task"]+"-"))
            self.assertEqual(folder.stat().st_mode & 0o777,0o700)
            path = folder/"test.tsv"
            path.write_bytes(self.data)
            return dict(id=args[2],path=str(path),filename=path.name,size=str(len(self.data)))
        if args[:3] == ("issue","comment","add"):
            self.writes.append(args)
            self.rows.append(dict(id=uid(),issue_id=actor["issue"],author_id=actor["agent"],author_type="agent",
                                  source_task_id=actor["task"],content=args[7],revision=1,parent_id=args[5]))
            return {}
        if args[:3] == ("issue","comment","list"):
            self.assertEqual(args[4:],("--thread",self.args[0],"--full"))
            return self.rows
        return {"issue":self.card,"project":self.team}[args[0]]

    def authorize(self, action, execution, nonce, context, *, recheck):
        recheck(self.rules[0],execution)
        recheck(self.rules[0],execution)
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

    def test_wrong_trigger_or_duplicate_candidate_stops_before_spend(self):
        for trigger in (uid(),None):
            with patch.dict(self.live,kind="comment",trigger_comment_id=trigger),self.assertRaises(PermissionError):
                f.run("freeze",*self.args)
        with patch.dict(self.question["subjects"][0],parent_id=uid()),self.assertRaises(PermissionError):
            f.run("freeze",*self.args)
        self.assertEqual(self.status,"not_registered")
        self.assertFalse(self.writes)

    def test_comment_route_check_is_read_only(self):
        with patch.dict(self.live,kind="comment",trigger_comment_id=self.args[0]), patch.object(f.guard,"request") as req:
            result=f.run("check",*self.args)
            self.assertTrue(result["reply_route"])
            self.assertEqual(result["question"],self.root)
            self.assertFalse(result["execution_permitted"])
            req.assert_not_called()

    def test_lost_post_ack_reconciles_by_original_id(self):
        def lost(actor,token,*args):
            value = self.native(actor,token,*args)
            if args[:3]==("issue","comment","add"):
                raise TimeoutError()
            return value
        with patch.object(f,"native",side_effect=lost), self.assertRaises(TimeoutError):
            f.run("freeze",*self.args)
        self.assertEqual(f.run("receipt",*self.args)["comment"],self.rows[-1]["id"])
        self.assertEqual(f.run("freeze",*self.args)["guard_status"],"unknown")
        self.assertEqual(len(self.writes),1)

    def test_bound_continuation_checks_both_plan_and_route(self):
        with patch.object(sys,"path",[str(root.parents[1]),*sys.path]):
            from decision_loop.resume import BoundWriter
        a = self.actor
        rt = SimpleNamespace(context=SimpleNamespace(agent_id=a["agent"],run_id=a["task"]),
                             checkpoint=SimpleNamespace(workspace_id=a["workspace"],
                             project_id=a["project"],issue_id=a["issue"]))
        r = self.rules[0]
        r["review_ref"].update(sha="a"*64,revision=1)
        r["candidate"]=self.question["candidate"]
        plan = dict(intent=self.execution,scope=r["id"],action=f.ACTION,purpose=f.PURPOSE,
                    candidate=r["candidate"],review=r["review_ref"]["id"],review_sha="a"*64)
        checks = []
        writer = BoundWriter(rt,f.native_guard,plan,lambda *args:checks.append(args))
        with patch.object(f,"guard",writer):
            result=f.run("freeze",*self.args)
            self.assertEqual(f.run("receipt",*self.args)["comment"],result["comment"])
        self.assertEqual(checks,[(r["id"],self.execution)]*2)
        self.assertEqual(len(self.writes),1)

    def test_route_change_after_prepare_prevents_consumption(self):
        def changed(action,execution,nonce,context,*,recheck):
            recheck(self.rules[0],execution)
            self.live.update(kind="comment",trigger_comment_id=uid())
            recheck(self.rules[0],execution)
            self.fail("consumption reached")
        with patch.object(f.guard,"authorize",side_effect=changed), self.assertRaises(PermissionError):
            f.run("freeze",*self.args)
        self.assertFalse(self.writes)

    def test_consumed_receipt_survives_review_and_attachment_loss(self):
        existing=f.run("freeze",*self.args)
        self.rules[0]["review_ref"]=None
        self.rows[0]["attachments"]=[]
        self.live.update(kind="comment",trigger_comment_id=uid())
        with patch.object(f.guard,"request",return_value=dict(execution=self.execution,scope=self.rules[0]["id"],
                decision=self.rules[0]["decision_id"],action=f.ACTION,status="writer_returned",task=self.actor["task"],
                refs=[self.rows[-1]["content"].split("独审 ")[1].split("。")[0]])):
            self.assertEqual(f.run("receipt",*self.args)["comment"],existing["comment"])
        self.assertEqual(len(self.writes),1)

    def test_reader_rejects_replaced_source_or_manifest(self):
        import role_reader
        p = dict(directory="ep",episode="ep",version="v1",
                 source_sha256="1"*64,freeze_sha256="2"*64)
        base = dict(issue_id=self.actor["issue"],episode="ep",text_version="v1",
                    source_sha256=p["source_sha256"],freeze_sha256=p["freeze_sha256"],
                    model_loaded=False,wav_written=False)
        for field in ("source_sha256","freeze_sha256"):
            for idx in (0,1):
                items = [base.copy(),base.copy()]
                items[idx][field] = "3"*64
                with patch("role_source.read_frozen",return_value=items[0]), patch.object(
                        role_reader,"read_index",return_value=items[1]), self.assertRaisesRegex(ValueError,"changed freeze"):
                    role_reader.inspect(self.actor["issue"],p,{})

    def test_cli_path_required(self):
        actor = self.actor
        with patch.dict(f.os.environ, MULTICA_CLI_PATH="multica"), patch.object(f.guard, "native_identity", return_value=(actor["task"],"fixture")):
            with self.assertRaises(PermissionError):
                original_native(actor,"fixture","issue","get",actor["issue"])

    def test_only_download_omits_output(self):
        a = self.actor
        prefix = ["/fixture/multica","--workspace-id",a["workspace"]]
        with patch.dict(os.environ,MULTICA_CLI_PATH=prefix[0]), patch.object(
                f.guard,"native_identity",return_value=(a["task"],"fixture")), patch.object(
                f.subprocess,"run",return_value=subprocess.CompletedProcess([],0,b"{}")) as invoke:
            for args in (["attachment","download",self.args[1],"-o","/fixture/output"],
                         ["issue","get",a["issue"]],["project","get",a["project"]],
                         ["issue","comment","list",a["issue"]],["issue","comment","add",a["issue"]]):
                self.assertEqual(original_native(a,"fixture",*args),{})
                fmt = [] if args[:2] == ["attachment","download"] else ["--output","json"]
                self.assertEqual(invoke.call_args.args[0],prefix+fmt+args)
                self.assertTrue(invoke.call_args.kwargs["check"])
            invoke.side_effect = subprocess.CalledProcessError(1,["fixture"])
            with self.assertRaises(subprocess.CalledProcessError):
                original_native(a,"fixture","attachment","download",self.args[1])
            self.assertEqual(invoke.call_count,6)

    def test_requires_bound_workdir_and_leaves_no_verified_download(self):
        self.assertEqual(list(self.workspace.iterdir()),[self.marker.parent])
        for key in ("agent_id","issue_id","managed_by"):
            data = json.loads(self.marker.read_bytes())
            self.marker.write_text(json.dumps({**data,key:uid()}))
            with self.assertRaises(PermissionError):
                f.run("freeze",*self.args)
            self.marker.write_text(json.dumps(data))
        self.marker.unlink()
        with self.assertRaises(FileNotFoundError):
            f.run("freeze",*self.args)
        self.assertEqual(self.writes,[])

    def test_untrusted_result_stops_before_guard_or_write(self):
        outside = self.workspace/"outside"
        outside.write_bytes(self.data)
        for fault in ("id","size","filename","path","extra","symlink","hardlink","changed","moved","failed"):
            def download(actor,token,*args):
                result = self.native(actor,token,*args)
                if args[:2] != ("attachment","download"):
                    return result
                path = Path(result["path"])
                if fault in result:
                    result[fault] = str(outside) if fault=="path" else uid()
                elif fault=="extra":
                    (path.parent/"extra").write_bytes(b"keep")
                elif fault in ("symlink","hardlink"):
                    path.unlink()
                    (path.symlink_to if fault=="symlink" else path.hardlink_to)(outside)
                elif fault=="changed":
                    path.write_bytes(b"x"*len(self.data))
                elif fault=="moved":
                    path.parent.rename(self.workspace/"moved")
                    path.parent.mkdir()
                    path.write_bytes(self.data)
                elif fault=="failed":
                    raise subprocess.CalledProcessError(1,["fixture"])
                return result
            with self.subTest(fault=fault), patch.object(f,"native",side_effect=download), patch.object(
                    f.guard,"request") as request:
                with self.assertRaises((OSError,ValueError,subprocess.CalledProcessError)):
                    f.run("freeze",*self.args)
                request.assert_not_called()
                self.assertEqual(outside.read_bytes(),self.data)
                self.assertFalse(self.writes)
        self.assertEqual(next(self.workspace.glob(".freeze-*/extra")).read_bytes(),b"keep")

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
