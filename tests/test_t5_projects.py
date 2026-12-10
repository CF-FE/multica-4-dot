from copy import deepcopy
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from t5_route_fixture import (Routes, PROJECT, APPROVER, WORKSPACE, JOB, APPROVAL, LEAD,
                             ACTION, VERSION, COMMENT, SIGNATURE, uid)
from t5_handoff.observe import digest, Unverified
from t5_handoff.projects import envelope, handle
from t5_handoff.routing import read_binding, change
from t5_handoff.sweep import sweep


class Project(Routes):
    workspace = WORKSPACE
    def __init__(self, key=JOB, project=PROJECT, number=1, endpoint="accepted"):
        super().__init__()
        self.project = project
        self.key = key
        self.approval_id = "project-request-" + str(number)
        self.root_id = uid(100 + number)
        target = self.target
        target.update(project_id=project, parent_id=self.root_id, thread_id=self.root_id)
        self.payload.update(request_id=self.approval_id, action="验收决定", version="r2", scope="核验附件",
                            endpoint=endpoint, issue_ref=f"https://example.org/i#comment-{self.root_id}")
        line = envelope(key, self.approval_id, "验收决定", "r2", "核验附件", endpoint)
        self.record.update(project_id=project, request_id=self.approval_id, parent_id=self.root_id,
                           thread_id=self.root_id, scope=line, issue_ref=self.payload["issue_ref"], identifier="DEV-8")
        self.comments[0].update(id=self.root_id, content="请示\n"+line)
        self.policy = dict(mode="managed", witness="g8-private-approval", approvers=[APPROVER],
                           workspace_id=WORKSPACE, instance_id="tencent", recipient="cloud-dot",
                           old_writer_stopped=True, cutover_ref="stop-confirmed",
                           actions={"验收决定":dict(endpoint=endpoint)})
        self.bad_gate = False
        self.unresolved = 0

    def approval(self, request):
        assert request == self.approval_id
        return super().approval(APPROVAL)

    def delivery(self, approval):
        result = super().delivery(approval)
        if result:
            result.update(thread_id=self.root_id,content=self.sent["content"])
        return result

    def sign(self):
        super().sign()
        self.history[0]["project_id"] = self.project
        self.comments[-1]["content"] = self.comments[-1]["content"].replace(ACTION,"验收决定").replace(VERSION,"r2")

    def call(self, service, name, args):
        if name in ("get_job","get_t5_binding"):
            b = read_binding(self.directory, self.key)
            gate = dict(job_id=self.key,generation=b["generation"],mode=b["mode"],sha256=digest(b))
            if name == "get_t5_binding":
                return dict(t5_binding=gate, unresolved=dict(scope=self.unresolved,unattributed=0))
            return dict(self.job(self.key),t5_binding=None if self.bad_gate else gate)
        if name == "get_result":
            assert args == {"job_id":self.key,"version":1}
            return deepcopy(self.results[0])
        if name == "reply_issue_thread":
            try:
                response = super().call(service, name, args)
                response["receipt"]["parent_id"] = self.root_id
                return response
            finally:
                if self.sent:
                    self.comments[-1]["parent_id"] = self.root_id
        return super().call(service,name,args)


class Projects(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = self.root / "routing"
        (self.directory / "bindings").mkdir(parents=True)
        (self.directory / "routing.lock").touch()
        self.p = Project()

    def execute(self, p=None):
        p = p or self.p
        p.directory = self.directory
        return handle(self.root,self.directory,p,p.mail("job",p.key),p.policy,lambda *_:p.call)

    def test_two_projects_and_two_jobs_no_manual_grant(self):
        for p in (self.p, Project("t5-b", PROJECT, 2), Project("t5-c",uid(55),3)):
            self.assertEqual(self.execute(p)["stage"], "delivered")
            p.sign()
            self.assertEqual(self.execute(p)["stage"],"matched")
            self.assertEqual(self.execute(p)["stage"],"matched")
            self.assertEqual((len(p.native_requests),len(p.mailbox_reports)),(1,1))

    def test_timeout_then_report_only(self):
        self.p.lose_native_ack = True
        with self.assertRaises(TimeoutError):
            self.execute()
        self.p.sign()
        self.p.lose_mail_ack = True
        with self.assertRaises(TimeoutError):
            self.execute()
        self.assertEqual(self.execute()["stage"],"matched")
        self.assertEqual((len(self.p.native_requests),len(self.p.mailbox_reports)),(1,1))

    def test_reopen_after_process_exits_between_post_and_response(self):
        child = """
import json, os, sys
from pathlib import Path
from test_t5_projects import Project, handle

root = Path(sys.argv[1])
p = Project()
p.directory = root / "routing"

def call(service, name, args):
    result = p.call(service, name, args)
    if name == "reply_issue_thread":
        (root / "native.json").write_text(json.dumps([p.sent, p.comments]))
        os._exit(86)
    return result

handle(root, p.directory, p, p.mail("job", p.key), p.policy, lambda *_: call)
"""
        env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
        child_run = subprocess.run([sys.executable, "-B", "-c", child, str(self.root)], env=env, timeout=10)
        self.assertEqual(child_run.returncode, 86)
        self.p.sent, self.p.comments = json.loads((self.root / "native.json").read_text())
        self.p.claim = True
        self.p.sign()
        self.assertEqual(self.execute()["stage"], "matched")
        self.assertEqual((len(self.p.native_requests), len(self.p.mailbox_reports)), (0, 1))

    def test_unconfirmed_send_does_not_repeat_native_request(self):
        self.p.lose_before_send = True
        with self.assertRaises(TimeoutError):
            self.execute()
        with self.assertRaisesRegex(Unverified, "check_original_claim"):
            self.execute()
        self.assertEqual(len(self.p.native_requests), 1)
        self.assertFalse(self.p.mailbox_reports)

    def test_missing_gateway_receipt_waits_for_readback_after_lost_ack(self):
        self.p.lose_native_ack = True
        with self.assertRaises(TimeoutError):
            self.execute()
        self.p.delivery_available = False
        with self.assertRaisesRegex(RuntimeError, "journal disposition unavailable"):
            self.execute()
        self.assertEqual(len(self.p.native_requests), 1)
        self.assertFalse(self.p.mailbox_reports)
        self.p.delivery_available = True
        self.p.sign()
        self.assertEqual(self.execute()["stage"], "matched")
        self.assertEqual((len(self.p.native_requests), len(self.p.mailbox_reports)), (1, 1))

    def test_new_job_cannot_reopen_closed_pilot_request_or_issue(self):
        from t5_handoff.managed import CLOSED_ISSUE, CLOSED_REQUEST

        for field, original in (("issue_id", CLOSED_ISSUE), ("request_id", CLOSED_REQUEST)):
            with self.subTest(field=field):
                project = Project()
                target = project.target if field == "issue_id" else project.payload
                target[field] = original
                with self.assertRaisesRegex(Unverified, "excluded_or_cancelled"):
                    self.execute(project)
                self.assertFalse(project.native_requests)

    def test_signature_from_unrelated_run_cannot_publish_result(self):
        self.execute()
        self.p.sign()
        self.p.history[0]["trigger_comment_id"] = self.p.root_id
        with self.assertRaisesRegex(Unverified, "run_not_proven"):
            self.execute()
        self.assertFalse(self.p.mailbox_reports)

    def test_conflicting_report_is_preserved_for_reconciliation(self):
        self.execute()
        self.p.sign()
        self.execute()
        self.p.results[0]["event_id"] = "another-writer"
        with self.assertRaisesRegex(Unverified, "receipt_mismatch"):
            self.execute()
        self.assertEqual(len(self.p.mailbox_reports), 1)

    def test_unclaimed_drain_and_existing_mention_do_not_dispatch(self):
        self.p.policy["mode"] = "drain"
        self.assertEqual(self.execute()["stage"], "approved")
        self.p.policy["mode"] = "managed"
        self.p.comments.append(dict(parent_id=self.p.root_id, id=COMMENT, content=f"mention://agent/{LEAD}"))
        with self.assertRaisesRegex(Unverified, "prior_delivery_unclear"):
            self.execute()
        self.assertFalse(self.p.native_requests)

    def test_read_only_claim_requires_exact_backend_principal_and_fingerprint(self):
        from multica_backend.action_journal import ActionConflict, ActionJournal
        from t5_handoff.managed import request_claimed

        self.execute()
        args = self.p.native_requests[0]
        db = self.root / "actions.sqlite3"
        journal = ActionJournal(db)
        fingerprint = ActionJournal.fingerprint("tencent", "reply_issue_thread",
                                                {k: v for k, v in args.items() if k not in ("instance_id", "request_id")})
        journal.claim(self.p.principal, args["request_id"], fingerprint)
        self.assertTrue(request_claimed(args, self.p.principal, state_path=db))
        self.assertFalse(request_claimed(args, "github:999", state_path=db))
        with self.assertRaises(ActionConflict):
            request_claimed({**args, "content": "changed"}, self.p.principal, state_path=db)
        with sqlite3.connect(db) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM native_operation_requests").fetchone(), (1,))

    def test_rejected_or_delivery_only(self):
        for p in (self.p,Project("t5-notify",PROJECT,2,"delivered")):
            if p is self.p:
                p.record.update(status="declined",decision="declined")
            self.execute(p)
            if p is self.p:
                self.assertIn("不执行",p.sent["content"])
            self.assertEqual(self.execute(p)["stage"],"matched")

    def test_evidence_scope_and_stale_target(self):
        for field in ("scope","version","request_id","action"):
            p=Project()
            p.payload[field]="other"
            with self.assertRaises((KeyError,Unverified,AssertionError)):
                self.execute(p)
            self.assertFalse(p.native_requests)
        self.p.record["lead_id"]=uid(80)
        with self.assertRaises(Unverified):
            self.execute()
        self.p=Project()
        self.p.cancelled=True
        with self.assertRaises(Unverified):
            self.execute()

    def test_gate_mismatch_and_inflight(self):
        self.p.bad_gate=True
        with self.assertRaises(Unverified):
            self.execute()
        self.p.bad_gate=False
        self.p.unresolved=1
        with self.assertRaises(Unverified):
            self.execute()
        self.assertEqual(read_binding(self.directory,JOB)["mode"],"prepared")
        self.assertFalse(self.p.native_requests)

    def test_drain_and_return(self):
        self.execute()
        self.p.policy["mode"]="drain"
        self.p.sign()
        self.assertEqual(self.execute()["stage"],"matched")
        b=read_binding(self.directory,JOB)
        self.assertEqual(b["mode"],"drain")
        change(self.directory,b,dict(b,mode="returned",generation=b["generation"]+1))
        with self.assertRaises(Unverified):
            change(self.directory,b,dict(b,mode="managed",generation=b["generation"]+1))

    def test_result_requires_native_reviewer(self):
        p=Project(endpoint="result")
        p.policy["actions"]["验收决定"].update(reviewer_type="member",reviewer_id=APPROVER)
        self.execute(p)
        self.assertNotIn("/note", p.sent["content"])
        p.sign()
        original = p.comments[-1]["content"]
        p.comments[-1]["content"] = "/note " + original
        with self.assertRaises(Unverified):
            self.execute(p)
        p.comments[-1]["content"] = original
        self.assertEqual(self.execute(p)["stage"],"delivered")
        p.comments.extend([dict(id=uid(500),author_type="agent",author_id=LEAD,parent_id=SIGNATURE,
                                type="comment",content="结果证据"),
                           dict(id=uid(501),author_type="member",author_id=APPROVER,parent_id=SIGNATURE,
                                type="comment",content="audit-handoff-result "+json.dumps(dict(
                                    accepted=True,result_comment_id=uid(500),action="验收决定",version="r2",
                                    handoff_id=p.sent["request_id"])))])
        self.assertEqual(self.execute(p)["stage"],"matched")

    def test_persistent_cursor_and_failure_isolation(self):
        p=self.p
        p.directory=self.directory
        other=Project("t5-other",uid(32),2)
        other.record["status"]="pending"
        class Inbox:
            def mail(self, name, key, *, project_hint=None):
                if name=="events":
                    return dict(events=[] if key!="0" else [dict(cursor=i,job_id=item.key,event_type="JOB_PERSISTED",
                        data=dict(payload_hash=digest(item.payload))) for i,item in enumerate((other,p),1)],
                                has_more=False,next_cursor=2)
                item=p if key==p.key else other
                return item.mail(name,key)
        def run(now):
            return sweep(self.root,{p.project:p.policy,other.project:other.policy},
                         lambda k:p if k==p.project else other,Inbox(),lambda *_:p.call,self.directory,now=now)
        p.bad_gate=True
        self.assertEqual(run(100)["stages"],{"review":1,"pending":1})
        p.bad_gate=False
        report=run(401)
        self.assertEqual(report["events"],0)
        self.assertEqual(report["attention"],[other.key])
        self.assertEqual(report["exceptions"][0]["kind"],"decision")
        p.sign()
        self.assertEqual(run(702)["stages"],{"matched":1,"pending":1})
        p.delivery_available=False
        self.assertEqual(run(1003)["stages"],{"matched":1,"pending":1})

    def test_both_real_gate_parsers_and_handoff_digest(self):
        import os
        import sys
        from types import SimpleNamespace
        from unittest.mock import patch
        from multica_backend.t5_routing import T5Routing
        with patch.object(sys,"path",[str(Path(__file__).resolve().parents[2]/"task-mailbox-mcp"),*sys.path]):
            from t5_routing import parse_binding, binding_receipt, matches_job, matches_result
        from t5_handoff.routing import path_for
        self.execute()
        self.p.sign()
        self.execute()
        record = parse_binding(path_for(self.directory,JOB).read_bytes(),JOB)
        with patch("multica_backend.t5_routing._OWNER_UID",os.getuid()):
            with T5Routing(self.directory).read(SimpleNamespace(route=None, request_id=uid(999))) as (items, _):
                self.assertEqual(items[0].receipt(),binding_receipt(record))
                self.assertTrue(items[0].matches(self.p.sent))
        self.assertTrue(matches_job(record,self.p.job(JOB)))
        self.assertTrue(matches_result(record,self.p.results[0]["event_id"],self.p.results[0]["result"]))

    def test_reuse_prior_delivery_without_reissuing(self):
        from t5_handoff.projects import plan
        p=self.p
        args,_=plan(p.job(JOB),p.record,None)
        args["request_id"]=uid(902)
        p.call("multica-backend","reply_issue_thread",args)
        p.sign()
        self.assertEqual(self.execute()["stage"], "matched")
        self.assertEqual(len(p.native_requests),1)
        self.assertEqual(p.results[0]["result"]["handoff_id"],uid(902))

    def test_intake_original_job_and_material_change(self):
        from t5_handoff.intake import prepare
        p=self.p
        request = dict(project_id=p.project,request_id=p.approval_id,action="验收决定",version="r2",scope="核验附件")
        first=prepare(request)
        request.update(target=p.target,sender="registrar",issue_ref=p.payload["issue_ref"])
        value=prepare(request)
        submitted=value["submit_job"]
        self.assertEqual(value["open_approval_request"]["scope"],first["parent_line"])
        self.assertEqual(submitted["job_id"], first["job_id"])
        self.assertEqual(digest(submitted["payload"]),submitted["payload_hash"])
        p.key=first["job_id"]
        p.comments[0]["content"]=p.record["scope"]=first["parent_line"]
        p.payload=submitted["payload"]
        p.comments[0]["revision"]=15
        self.assertEqual(self.execute()["stage"],"delivered")
        p.payload["scope"]="扩展执行范围"
        with self.assertRaises(Unverified):
            self.execute()
        self.assertEqual(len(p.native_requests),1)

    def test_observe_requires_no_write_transport(self):
        p=self.p
        p.policy["mode"]="observe"
        self.assertEqual(self.execute()["stage"],"approved")
        self.assertIsNone(read_binding(self.directory,p.key))
        self.assertFalse(p.native_requests)

    def test_both_legacy_jobs_are_read_only_even_with_managed_project(self):
        from unittest.mock import patch
        legacy=["t5-clou157-20261209-01","t5-clou158-20261209-01"]
        p=self.p
        class Inbox:
            def mail(self,name,key, *, project_hint=None):
                if name=="events":
                    return dict(events=[dict(cursor=i,job_id=j,event_type="JOB_PERSISTED",
                        data=dict(payload_hash=digest(p.payload))) for i,j in enumerate(legacy,1)],next_cursor=2,has_more=False)
                return p.mail(name,key)
        with patch("t5_handoff.sweep.reconcile",return_value=(
                dict(version=1,event_id="event",result_hash="0"*64),"matched")) as check:
            stats=sweep(self.root,{p.project:p.policy},lambda k:p,Inbox(),
                        lambda *_:self.fail("legacy write path"),self.directory)
        self.assertEqual(check.call_count,2)
        self.assertEqual(stats["coverage"]["observe"],2)
        self.assertEqual(stats["stages"],{"matched":2})

    def test_note_is_only_a_prefix_for_a_single_receipt(self):
        from t5_handoff.projects import acceptance
        self.execute()
        self.p.sign()
        marker = self.p.comments[-1]["content"]
        self.assertEqual(acceptance("/note " + marker), acceptance(marker))
        for invalid in ("/note 未签收\n" + marker, "/note " + marker + "\n拒绝",
                        "/notes " + marker, "/note " + marker + "\n" + marker):
            with self.subTest(invalid=invalid), self.assertRaises(Unverified):
                acceptance(invalid)

    def test_explicit_acceptance_then_unique_marker(self):
        from t5_handoff.projects import acceptance
        p = self.p
        self.execute()
        p.sign()
        body = json.loads(p.comments[-1]["content"].split(" ",1)[1])
        marker = "audit-handoff-accepted " + json.dumps(dict(body,next_step="由发起方核对原件后结案"))
        for first in ("我已签收本次受控转达。下一步由发起方核对原件后结案。",
                      "已签收本次 T5 投递，下一步由发起方核对原件后结案。"):
            self.assertEqual(acceptance(first+"\n"+marker),acceptance(marker))
        for bad in ("未签收", "已签收但不同意", "已签收。下一步另行制作", "示例", "已签收\n"+marker):
            with self.assertRaises(Unverified):
                acceptance(bad+"\n"+marker)
        p.comments[-1]["content"]=first+"\n"+marker
        p.history[0]["status"]="running"
        with self.assertRaises(Unverified):
            self.execute()
        p.history[0]["status"]="completed"
        self.assertEqual(self.execute()["stage"],"matched")
        self.assertEqual(len(p.native_requests),1)

    def test_read_timeout_keeps_known_project_owner(self):
        p=self.p
        p.directory=self.directory
        class Inbox:
            def mail(self,name,key, *, project_hint=None):
                if name=="events":
                    return dict(events=[] if key!="0" else [dict(cursor=1,job_id=p.key,event_type="JOB_PERSISTED",
                         data=dict(payload_hash=digest(p.payload)))],has_more=False,next_cursor=1)
                if p.sent:
                    raise TimeoutError()
                return p.mail(name,key)
        def run(now):
            return sweep(self.root,{p.project:p.policy},lambda _:p,Inbox(),lambda *_:p.call,self.directory,now=now)
        self.assertEqual(run(100)["stages"],{"delivered":1})
        report=run(401)
        self.assertEqual(report["coverage"]["managed"],1)
        self.assertEqual(report["exceptions"],[dict(project_id=p.project,job_id=p.key,kind="review")])

    def test_project_drain_is_idempotent_and_isolated(self):
        import runpy
        import sqlite3
        op=runpy.run_path(str(Path(__file__).resolve().parents[1]/"deployment/t5-handoff/drain.py"))["drain"]
        other=Project("t5-alt",uid(55),3)
        self.execute()
        self.execute(other)
        policy=self.root/"projects.json"
        policy.write_text(json.dumps(dict(projects={p.project:p.policy for p in (other,self.p)})))
        with sqlite3.connect(self.root/"state.db") as db:
            db.execute("CREATE TABLE jobs(project TEXT,due INTEGER)")
        for _ in range(2):
            op(self.root,self.directory,policy,self.p.project)
        self.assertEqual(read_binding(self.directory,JOB)["generation"],3)
        self.assertEqual(read_binding(self.directory,JOB)["mode"],"drain")
        self.assertEqual(read_binding(self.directory,other.key)["mode"],"managed")
