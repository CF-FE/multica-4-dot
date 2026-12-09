"""The standard path starts at native intake and re-enters through the timer sweep."""
from copy import deepcopy
from tempfile import TemporaryDirectory
import unittest

from test_t5_fast_sweep import Scenario
from t5_handoff.intake import prepare_standard, STANDARD_ACTION
from t5_handoff.standard import prepare_card
from t5_handoff.observe import Unverified


class StandardCutover(unittest.TestCase):
    def setUp(self):
        c = self.c = Scenario(self.enterContext(TemporaryDirectory()))
        p = self.p = c.a
        p.policy.update(standard={"after_cursor": 0, "after_utc": "2026-12-09T02:00:00Z"},
                        pilot_jobs={"t5-old": "a"*64}, project_id=p.project,
                        issue_base_url="https://example.org/space/issues")
        p.policy["actions"][STANDARD_ACTION] = {"endpoint": "accepted"}
        project = dict(id=p.project, workspace_id=p.workspace, lead_id=p.record["lead_id"], lead_type="agent")
        issue = dict(id=p.target["issue_id"], workspace_id=p.workspace, project_id=p.project)
        request = dict(request_key="acceptance-01", version="r2", subject="验收清单",
                       business_action="确认交付口径", boundary="只转达，不执行")
        draft = prepare_standard(request,p.policy,project,issue)
        p.comments[0].update(content=draft["parent_line"], created_at="2026-12-09T03:00:00Z")
        thread = dict(instance_id="tencent", workspace_id=p.workspace, project_id=p.project,
                      issue_id=issue["id"], thread_id=p.root_id, comments=p.comments, complete=True)
        params = prepare_standard(request,p.policy,project,issue,thread=thread,parent_id=p.root_id)
        p.key = draft["job_id"]
        p.approval_id = draft["request_id"]
        p.payload = params["submit_job"]["payload"]
        p.record.update(params["open_approval_request"],opened_at="2026-12-09T03:01:00Z",
                        issue_status="in_progress")
        job = p.job
        self.created = "2026-12-09T03:02:00Z"
        p.job = lambda key: dict(job(key),created_at=self.created)
        c.jobs = {p.key:p,c.b.key:c.b}
        c.b.policy["mode"]="observe"

    def test_no_per_item_configuration_or_replay(self):
        c,p = self.c,self.p
        before = deepcopy(p.policy)
        p.record.update(status="pending",decision=None)
        self.assertEqual(c.run(10)["stages"].get("pending"),1)
        self.assertIsNone(p.sent)
        p.record.update(status="approved",decision="approved")
        self.assertEqual(c.run(311)["stages"].get("delivered"),1,c.traces)
        c.sign(p)
        p.comments[-1]["content"]=p.comments[-1]["content"].replace("验收决定",STANDARD_ACTION)
        self.assertEqual(c.run(612)["stages"].get("matched"),1,c.traces)
        self.assertEqual(c.run(90000)["stages"].get("matched"),1,c.traces)
        self.assertEqual((len(p.native_requests),len(p.mailbox_reports)),(1,1))
        self.assertEqual(before,p.policy)

    def test_watermark_and_original_sources(self):
        p,c = self.p,self.c
        early="2026-12-09T02:00:00Z"
        for index,(obj,key,bad) in enumerate([
            (p.policy["standard"],"after_cursor",1),
            (p.record,"opened_at",early),(p.comments[0],"created_at",early),
            (p.record,"issue_status","done"),(p.policy,"old_writer_stopped",False),
            (p.record,"attested_at",early)]):
            prior=obj[key]
            obj[key]=bad
            self.assertEqual(c.run(310*index+10)["stages"].get("review"),1,c.traces)
            self.assertIsNone(p.sent)
            obj[key]=prior
        self.created=early
        c.run(3000)
        self.assertIsNone(p.sent)

    def test_replay_does_not_convert_pilot_to_standard(self):
        p,c=self.p,self.c
        p.policy["pilot_jobs"][p.key]=p.job(p.key)["payload_hash"]
        self.assertEqual(c.run(10)["coverage"]["drain"],1)
        self.assertIsNone(p.sent)

    def test_project_cli_reads_original_parent_without_hand_entered_identifiers(self):
        from test_t5_intake_standard import StandardIntakeTests, PARENT, PROJECT
        fixture = StandardIntakeTests()
        fixture.setUp()
        fixture.enrollment["standard"] = self.p.policy["standard"]
        enrollment = {PROJECT:fixture.enrollment}
        issue = dict(fixture.issue,identifier="DEV-9",status="in_progress")
        rows = fixture.thread["comments"]
        for row in rows:
            row.pop("deleted_at",None)
            row["created_at"]="2026-12-09T03:01:00Z"

        def read(workspace,*args):
            self.assertEqual(workspace,issue["workspace_id"])
            return {"issue get":issue, "project get":fixture.project,
                    "issue comment":rows}[" ".join(args[:2])]

        self.assertEqual(prepare_card(enrollment,"DEV-9",fixture.request,read=read),fixture.draft)
        result = prepare_card(enrollment,"DEV-9",parent=PARENT,read=read)
        self.assertEqual(result["submit_job"]["job_id"],fixture.draft["job_id"])
        issue["status"]="done"
        with self.assertRaisesRegex(Unverified,"inactive_issue"):
            prepare_card(enrollment,"DEV-9",parent=PARENT,read=read)
