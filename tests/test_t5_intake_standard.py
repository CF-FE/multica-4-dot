from copy import deepcopy
import json
import subprocess
import sys
from types import SimpleNamespace
import unittest
from uuid import UUID

from t5_handoff.intake import STANDARD_ACTION, prepare_standard, validate_standard_scope, workspace_delegation
from t5_handoff.observe import Unverified, digest
from t5_handoff.projects import resolve


WORKSPACE, PROJECT, ISSUE, LEAD, APPROVER, ROOT, PARENT, OTHER = (
    str(UUID(int=n)) for n in range(1, 9)
)


class StandardIntakeTests(unittest.TestCase):
    def setUp(self):
        self.project = {"workspace_id": WORKSPACE, "project_id": PROJECT, "lead_id": LEAD,
                        "lead_type": "agent"}
        self.issue = {"workspace_id": WORKSPACE, "project_id": PROJECT, "id": ISSUE, "status": "in_progress"}
        self.enrollment = {"project_id": PROJECT, "workspace_id": WORKSPACE,
                           "instance_id": "tencent", "recipient": "cloud-dot",
                           "issue_base_url": "http://multica.example:3000/work-space/issues",
                           "approvers": [APPROVER], "actions": {STANDARD_ACTION: {"endpoint": "accepted"}}}
        self.request = {"request_key": "native-prepare-7", "version": "r4", "subject": "第七集底稿",
                        "business_action": "选用 A 作为下一轮底稿",
                        "boundary": '限于当前集和版本。\n保留批注「草稿」。'}
        self.draft = self.prepare()
        self.thread = {"instance_id": "tencent", "workspace_id": WORKSPACE, "project_id": PROJECT,
                       "issue_id": ISSUE, "thread_id": PARENT, "complete": True, "comments": [
                           {"id": ROOT, "issue_id": ISSUE, "parent_id": None, "type": "comment",
                            "content": "原讨论", "deleted_at": None},
                           {"id": PARENT, "issue_id": ISSUE, "parent_id": ROOT, "type": "comment",
                            "author_type": "agent", "author_id": LEAD, "deleted_at": None,
                            "content": "提请决定。\n" + self.draft["parent_line"]},
                       ]}

    def prepare(self, **evidence):
        return prepare_standard(self.request, self.enrollment, self.project, self.issue, **evidence)

    def bind(self, **evidence):
        return self.prepare(thread=evidence.get("thread", self.thread),
                            parent_id=evidence.get("parent_id", PARENT))

    def test_offline_intake_cli_only_previews_and_live_params_bind_the_original_thread(self):
        data = {"request": self.request, "enrollment": self.enrollment, "project": self.project,
                "issue": self.issue}

        command = [sys.executable, "-B", "-m", "t5_handoff.intake"]
        outcome = subprocess.run(command + ["--standard"], input=json.dumps(data),
                                 text=True, capture_output=True, check=True)
        self.assertEqual(json.loads(outcome.stdout), {"preview": True, **self.draft})
        data.update(thread=self.thread, parent_id=PARENT)
        outcome = subprocess.run(command + ["--standard"], input=json.dumps(data),
                                 text=True, capture_output=True)
        self.assertEqual(outcome.returncode, 2)
        self.assertIn("standard_preview_only", outcome.stderr)
        self.assertEqual(outcome.stdout, "")
        bound = self.bind()
        payload = bound["submit_job"]["payload"]
        raw = dict(payload, project_id=PROJECT)
        outcome = subprocess.run(command, input=json.dumps(raw), text=True, capture_output=True)
        self.assertEqual(outcome.returncode, 2)
        self.assertIn("standard_live_entry_required", outcome.stderr)
        self.assertEqual(outcome.stdout, "")
        self.assertEqual(bound["open_approval_request"], {
            "project_id": PROJECT,
            "request_id": self.draft["request_id"],
            "issue_ref": f"http://multica.example:3000/work-space/issues/{ISSUE}#comment-{PARENT}",
            "scope": self.draft["parent_line"],
        })
        submitted = bound["submit_job"]
        self.assertEqual(submitted["job_id"], "t5-" + digest([PROJECT, self.draft["request_id"]]))
        self.assertTrue(self.draft["request_id"].startswith("t5-standard-"))
        self.assertEqual((payload["action"], payload["version"], payload["endpoint"]),
                         (STANDARD_ACTION, self.request["version"], "accepted"))
        self.assertEqual(payload["target"], {
            "instance_id": "tencent", "workspace_id": WORKSPACE, "project_id": PROJECT,
            "issue_id": ISSUE, "thread_id": ROOT, "parent_id": PARENT,
            "target_type": "agent", "target_id": LEAD,
        })
        self.assertEqual(submitted["payload_hash"], digest(payload))
        self.assertEqual(validate_standard_scope(payload["scope"]), {
            field: self.request[field] for field in ("subject", "business_action", "boundary")
        })

    def test_replay_ignores_comment_revision_but_material_change_cannot_reuse_original_scope(self):
        frozen = self.bind()
        self.thread["comments"][1]["revision"] = 12
        self.assertEqual(self.bind(), frozen)
        self.request["boundary"] = "另加入第八集"
        self.assertEqual(self.prepare()["job_id"], self.draft["job_id"])
        with self.assertRaisesRegex(Unverified, "standard_original_scope"):
            self.bind()
        self.request["request_key"] += "-new"
        self.assertNotEqual(self.prepare()["job_id"], self.draft["job_id"])

    def test_restart_can_recover_the_frozen_request_only_from_its_original_comment(self):
        frozen = self.bind()
        self.request = None
        self.assertEqual(self.bind(), frozen)
        with self.assertRaisesRegex(Unverified, "standard_request"):
            self.prepare()
        parent = self.thread["comments"][1]
        parent["content"] += "\n" + self.draft["parent_line"]
        with self.assertRaisesRegex(Unverified, "standard_original_scope"):
            self.bind()
        marker = json.loads(self.draft["parent_line"])
        marker["request_id"] = "t5-standard-invalid"
        parent["content"] = json.dumps(marker)
        with self.assertRaisesRegex(Unverified, "standard_original_scope"):
            self.bind()

    def test_missing_fields_and_controls_fail_early(self):
        for field, value in (("boundary", ""), ("subject", " fake"), ("business_action", "slash:"),
                             ("boundary", ["one"])):
            original = self.request[field]
            with self.subTest(field=field, value=value):
                self.request[field] = value
                with self.assertRaisesRegex(Unverified, "standard_scope"):
                    self.prepare()
                self.request[field] = original
        scope = validate_standard_scope(json.loads(self.draft["parent_line"])["scope"])
        self.assertEqual(scope["subject"], self.request["subject"])
        for invalid in ("对象 \"a\"\n拟请示的业务动作 \"b\"", "对象 \"a\"\n拟请示的业务动作 \"b\"\n边界 false",
                        "对象 \"a\"\n拟请示的业务动作 \"b\"\n边界 \"c\"\n另条 \"d\""):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(Unverified, "standard_scope"):
                validate_standard_scope(invalid)

    def test_only_the_exact_complete_native_origin_is_eligible(self):
        for key, value in (("project_id", OTHER), ("complete", False), ("thread_id", OTHER)):
            with self.subTest(key=key), self.assertRaisesRegex(Unverified, "standard_thread"):
                self.bind(thread={**self.thread, key: value})
        for key, value, reason in (("deleted_at", "2026-01-01", "standard_thread"),
                                   ("parent_id", OTHER, "standard_thread"),
                                   ("parent_id", PARENT, "standard_thread"),
                                   ("content", "篡改\n", "standard_original_scope"),
                                   ("author_id", OTHER, "standard_registrar")):
            thread = deepcopy(self.thread)
            thread["comments"][1][key] = value
            with self.subTest(key=key, value=value), self.assertRaisesRegex(Unverified, reason):
                self.bind(thread=thread)
        with self.assertRaisesRegex(Unverified, "standard_thread"):
            self.bind(parent_id=OTHER)
        with self.assertRaisesRegex(Unverified, "standard_directory"):
            prepare_standard(self.request, self.enrollment, self.project, {**self.issue, "project_id": OTHER})
        with self.assertRaisesRegex(Unverified, "standard_enrollment"):
            prepare_standard(self.request, {**self.enrollment, "project_id": OTHER}, self.project, self.issue)

    def test_generated_arguments_match_the_worker_independent_origin_check(self):
        bound = self.bind()
        job = {**bound["submit_job"], "cancel_requested": False, "created_at": "2026-12-09T10:50:03Z"}
        self.thread["comments"][1]["created_at"] = "2026-12-09T10:50:01Z"
        receipt = {**bound["open_approval_request"], "complete": True, "status": "pending",
                   "instance_id": "tencent", "workspace_id": WORKSPACE, "issue_id": ISSUE,
                   "thread_id": ROOT, "parent_id": PARENT, "lead_id": LEAD, "lead_type": "agent",
                   "opened_by": f"multica-agent-{LEAD}", "opened_at": "2026-12-09T10:50:02Z",
                   "comments": self.thread["comments"]}
        source = SimpleNamespace(project=PROJECT, workspace=WORKSPACE, principal="fixture",
                                 approval=lambda key: receipt.copy())
        policy = {**self.enrollment, "standard": {"after_cursor": 11, "after_utc": "2026-12-09T10:50:00Z"},
                  "submission_cursor": 12}
        self.assertEqual(resolve(source, job, policy)["issue_ref"], receipt["issue_ref"])
        with self.assertRaisesRegex(Unverified, "outside_cutover"):
            resolve(source, job, {**policy, "submission_cursor": 11})
        self.thread["comments"][1]["content"] += "\n" + self.draft["parent_line"]
        with self.assertRaisesRegex(Unverified, "standard_original_scope"):
            resolve(source, job, policy)

    def test_enrollment_and_registration_authority(self):
        parent = self.thread["comments"][1]
        parent.update(author_type="member", author_id=APPROVER)
        self.assertEqual(self.bind()["submit_job"]["payload"]["sender"], f"multica-agent-{LEAD}")
        parent.update(author_type="agent", author_id=OTHER)
        self.enrollment["registrars"] = [f"multica-agent-{OTHER}"]
        self.assertEqual(self.bind()["submit_job"]["payload"]["sender"], f"multica-agent-{OTHER}")
        self.enrollment["issue_base_url"] = "http://someone@multica.example/work-space/issues"
        with self.assertRaisesRegex(Unverified, "standard_issue_base"):
            self.bind()
        self.enrollment["actions"] = {"t5-receipt-check": {}}
        with self.assertRaisesRegex(Unverified, "standard_enrollment"):
            self.prepare()

    def test_workspace_delegation_keeps_old_projection_and_checks_the_actual_anchor_time(self):
        self.enrollment["source"] = "workspace"
        self.assertIsNone(workspace_delegation(self.enrollment))
        old = self.bind()
        self.enrollment.update(delegation_id="scope-generation-1", eligible_after="2026-12-09T04:00:00Z")
        self.assertEqual(self.prepare(), self.draft)
        parent = self.thread["comments"][1]
        for value, code in ((None, "standard_origin_time_unverified"),
                            ("2026-12-09T04:00:00", "standard_origin_time_unverified"),
                            ("2026-12-09T12:00:00+08:00", "standard_before_eligibility")):
            parent["created_at"] = value
            with self.subTest(value=value), self.assertRaisesRegex(Unverified, code):
                self.bind()
        parent["created_at"] = "2026-12-09T04:00:01+00:00"
        self.assertEqual(self.bind(), old)
        for value in (None, " naïve", "2026-12-09T04:00:00"):
            with self.subTest(eligible_after=value), self.assertRaisesRegex(Unverified, "standard_enrollment_unverified"):
                workspace_delegation(dict(self.enrollment, eligible_after=value))
        with self.assertRaisesRegex(Unverified, "standard_enrollment_unverified"):
            workspace_delegation(dict(self.enrollment, source="explicit"))


if __name__ == "__main__":
    unittest.main()
