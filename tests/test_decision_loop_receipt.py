from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

from decision_loop.checkpoint import Checkpoint, canonical
from decision_loop.receipt import NativeMultica, NativeReceiptError, ReceiptContext, result_receipt


WORKSPACE, PROJECT, ISSUE, LEAD, ROLE, RUN, PARENT, COMMENT, TARGET_RUN, REPLY = (
    str(UUID(int=n)) for n in range(1, 11)
)
NOW = "2026-11-30T01:00:00Z"
REPORT = {"action_id": "render take", "target_version": "v2", "outcome": "failure",
          "expected": "speed >= 90%", "observed": "82%", "evidence_refs": ["artifact:trial-v2"]}


def run(run_id, agent_id, **fields):
    return dict(id=run_id, agent_id=agent_id, issue_id=ISSUE, workspace_id=WORKSPACE, **fields)


class MulticaFixture:
    def __init__(self):
        self.context = ReceiptContext(WORKSPACE, ISSUE, LEAD, RUN, PARENT)
        self.history = [run(RUN, LEAD, status="running", trigger_comment_id=PARENT)]
        self.rows = [dict(id=PARENT, parent_id=None, issue_id=ISSUE, content="Original request")]
        self.posts = []
        self.failure = None
        self.admission = None

    def bind(self, checkpoint):
        return self.context

    def knowledge_admin(self, context):
        return ROLE

    def comments(self, context):
        return deepcopy(self.rows)

    def runs(self, context):
        return deepcopy(self.history)

    def add_comment(self, context, key, content, steer_run_id):
        self.posts.append((key, context.parent_id, content, steer_run_id))
        if self.failure == "not_visible":
            raise NativeReceiptError("fixture timeout")
        row = dict(id=COMMENT, issue_id=ISSUE, author_type="agent", author_id=context.agent_id,
                   source_task_id=context.run_id, parent_id=context.parent_id, type="comment", content=content)
        self.rows.append(row)
        if self.failure == "response_lost":
            raise NativeReceiptError("fixture response lost")
        return dict(row, trigger_outcomes=[dict(target_type="agent", target_id=ROLE, status=self.admission)])


class ReceiptTest(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.checkpoint = Checkpoint(Path(temporary.name) / "state.db", workspace_id=WORKSPACE,
                                     project_id=PROJECT, issue_id=ISSUE, checkpoint_id="c1",
                                     caller_scope=f"multica-agent-{LEAD}")
        self.native = MulticaFixture()

    def receipt(self, **changes):
        return result_receipt(self.checkpoint, self.native, dict(REPORT, **changes))

    def test_confirmed_failure_without_decision_posts_one_native_mention(self):
        first = self.receipt()
        second = self.receipt()
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "posted")
        self.assertEqual(first["knowledge"]["status"], "mentioned")
        self.assertEqual(len(self.native.posts), 1)
        key, parent, content, steer = self.native.posts[0]
        self.assertEqual((key, parent, steer), (first["receipt_id"], PARENT, None))
        self.assertEqual(content.count(f"(mention://agent/{ROLE})"), 1)
        self.assertFalse(content.startswith("/note"))

    def test_unknown_can_be_followed_by_success_without_failure_handoff(self):
        unknown = self.receipt(outcome="unknown", observed="", evidence_refs=[], share_case=True)
        self.assertEqual(unknown["status"], "unknown")
        self.assertEqual(self.native.posts, [])
        success = self.receipt(outcome="success", observed="91% after recovering from a failure")
        self.assertEqual(success["knowledge"]["status"], "not_requested")
        self.assertTrue(self.native.posts[0][2].startswith("/note "))
        self.assertNotIn("mention://", self.native.posts[0][2])
        with self.assertRaisesRegex(ValueError, "different input"):
            self.receipt()

    def test_success_with_explicit_sharing_posts_one_success_mention(self):
        result = self.receipt(outcome="success", observed="91%", share_case=True)
        self.assertEqual(result, self.receipt(outcome="success", observed="91%", share_case=True))
        self.assertEqual(result["knowledge"]["status"], "mentioned")
        self.assertEqual(len(self.native.posts), 1)
        content = self.native.posts[0][2]
        self.assertEqual(content.splitlines()[0], "结果回执 · 已确认成功")
        self.assertEqual(content.count(f"(mention://agent/{ROLE})"), 1)

    def test_failure_requires_evidence_and_cannot_supply_a_mention(self):
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.receipt(evidence_refs=[])
        with self.assertRaisesRegex(ValueError, "mentions"):
            self.receipt(observed=f"[@other](mention://agent/{LEAD})")
        self.assertEqual(self.native.posts, [])

    def test_reply_lost_uses_original_author_run_and_queued_then_started_evidence(self):
        self.native.failure = "response_lost"
        first = self.receipt()
        self.assertEqual(first["comment_id"], COMMENT)
        self.assertEqual(first["knowledge"]["status"], "mentioned")
        resumed = str(UUID(int=20))
        self.native.history += [run(resumed, LEAD, status="running"),
                                run(TARGET_RUN, ROLE, status="queued", trigger_comment_id=COMMENT)]
        self.native.context = replace(self.native.context, run_id=resumed, parent_id=None)
        self.assertEqual(self.receipt()["knowledge"]["status"], "queued")
        self.native.history[-1].update(status="running", started_at=NOW)
        reconciled = self.receipt()
        self.assertEqual(reconciled["source_run_id"], RUN)
        self.assertEqual(reconciled["knowledge"], {"status": "delivered", "mode": "run",
                                                  "run_id": TARGET_RUN, "started_at": NOW})
        self.assertEqual(len(self.native.posts), 1)

    def test_existing_run_requires_linked_supplement_and_separately_confirms_knowledge_reply(self):
        self.native.history.append(run(TARGET_RUN, ROLE, status="running", can_supplement=True,
                                       started_at=NOW, trigger_comment_id=PARENT))
        self.native.admission = "steered"
        first = self.receipt()
        self.assertEqual(self.native.posts[0][3], TARGET_RUN)
        self.assertEqual(first["knowledge"]["status"], "unknown")
        supplement = {"task_id": TARGET_RUN, "status": "delivered", "delivered_at": NOW, "agent_id": LEAD}
        self.native.rows[-1]["supplements"] = [supplement]
        self.assertEqual(self.receipt()["knowledge"]["status"], "unknown")
        supplement["agent_id"] = ROLE
        supplement["delivered_at"] = None
        self.assertEqual(self.receipt()["knowledge"]["status"], "unknown")
        supplement["delivered_at"] = NOW
        self.assertEqual(self.receipt()["knowledge"]["mode"], "supplement")

        data = dict(comment_id=COMMENT, bank_id="project-bank", document_id="case-1")
        reply = dict(id=REPLY, issue_id=ISSUE, parent_id=PARENT, author_id=ROLE, author_type="agent",
                     source_task_id=RUN, type="comment", content="/note decision-loop-knowledge-v1 " + json.dumps(data))
        self.native.rows.append(reply)
        self.assertEqual(self.receipt()["knowledge"]["status"], "delivered")
        reply["source_task_id"] = TARGET_RUN
        returned = self.receipt()["knowledge"]
        self.assertEqual(returned["status"], "returned")
        self.assertEqual(returned["reply"], dict(data, comment_id=REPLY))
        self.assertEqual(len(self.native.posts), 1)

    def test_invisible_post_replay_does_not_resend(self):
        self.native.failure = "not_visible"
        first = self.receipt()
        second = self.receipt()
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "unknown")
        self.assertEqual(first["knowledge"]["status"], "unknown")
        self.assertEqual(len(self.native.posts), 1)

    def test_already_claimed_without_a_response_stays_read_only(self):
        intent = canonical([REPORT["action_id"], REPORT["target_version"]])
        key, _ = self.checkpoint.freeze("result_receipt", intent, dict(REPORT, decision_id=None, share_case=False))
        self.checkpoint.claim("result_receipt", intent)
        self.assertEqual(self.receipt()["receipt_id"], key)
        self.assertEqual(self.native.posts, [])

    def test_same_content_with_wrong_source_run_cannot_confirm_post(self):
        self.receipt()
        self.native.rows[-1]["source_task_id"] = TARGET_RUN
        with self.assertRaisesRegex(NativeReceiptError, "attributed"):
            self.receipt()
        self.assertEqual(len(self.native.posts), 1)


class NativeCommandTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.checkpoint = Checkpoint(Path(temp.name) / "state.db", workspace_id=WORKSPACE,
                                     project_id=PROJECT, issue_id=ISSUE, checkpoint_id="c1",
                                     caller_scope=f"multica-agent-{LEAD}")
        self.env = dict(MULTICA_TOKEN="mat_fixture", MULTICA_SERVER_URL="https://fixture.invalid",
                        MULTICA_TASK_ID=RUN, MULTICA_AGENT_ID=LEAD, MULTICA_WORKSPACE_ID=WORKSPACE,
                        MULTICA_CLI_PATH="/fixture/multica")

    def make_adapter(self):
        with patch.dict("os.environ", self.env, clear=True):
            return NativeMultica(knowledge_roles={WORKSPACE: ROLE})

    def test_scoped_cli_wire_with_ordinary_comment_and_explicit_steer(self):
        calls = []
        native = self.make_adapter()
        fixture = MulticaFixture()
        fixture.history.append(run(TARGET_RUN, ROLE, status="running", trigger_comment_id=PARENT,
                                   started_at=NOW, can_supplement=True))

        def command(argv, *, env, input, **kwargs):
            self.assertEqual(env, self.env)
            self.assertEqual(argv[0], "/fixture/multica")
            self.assertEqual(argv[-2:], ["--output", "json"])
            args = argv[1:-2]
            calls.append(args)
            hint = ""
            if args == ["issue", "get", ISSUE]:
                data = dict(id=ISSUE, workspace_id=WORKSPACE, project_id=PROJECT)
            elif args == ["project", "get", PROJECT]:
                data = dict(id=PROJECT, workspace_id=WORKSPACE, lead_id=LEAD, lead_type="agent")
                hint = "2 resource(s) attached — run multica project resource list to view."
            elif args == ["agent", "get", ROLE]:
                data = dict(id=ROLE, workspace_id=WORKSPACE)
            elif args == ["issue", "runs", ISSUE]:
                data = fixture.history
            elif args == ["issue", "comment", "list", ISSUE, "--full"]:
                data = fixture.rows
            else:
                self.assertEqual(args[:6], ["issue", "comment", "add", ISSUE,
                                            "--content-stdin", "--idempotency-key"])
                self.assertEqual(args[7:], ["--parent", PARENT, "--steer", TARGET_RUN])
                data = fixture.add_comment(fixture.context, args[6], input.decode("utf-8").removesuffix("\n"), TARGET_RUN)
                fixture.rows[-1]["supplements"] = [dict(task_id=TARGET_RUN, status="delivered", delivered_at=NOW)]
                hint = "Comment added to issue FIX-1."
            return CompletedProcess(argv, 0, stdout=json.dumps(data).encode(), stderr=hint.encode())

        with patch("decision_loop.receipt.subprocess.run", side_effect=command):
            result = result_receipt(self.checkpoint, native, REPORT)
        self.assertEqual(result["source_run_id"], RUN)
        self.assertEqual(result["comment_id"], COMMENT)
        self.assertEqual(result["knowledge"]["run_id"], TARGET_RUN)
        self.assertEqual(result["knowledge"]["mode"], "supplement")
        self.assertEqual(len([args for args in calls if args[:3] == ["issue", "comment", "add"]]), 1)

    def test_reject_operator_pat_before_subprocess_and_incomplete_history(self):
        self.env["MULTICA_TOKEN"] = "mul_fixture"
        with patch("decision_loop.receipt.subprocess.run") as command:
            with self.assertRaisesRegex(NativeReceiptError, "identity"):
                self.make_adapter().bind(self.checkpoint)
            command.assert_not_called()
        partial = CompletedProcess([], 0, stdout=b"[]", stderr=b"Next thread cursor: --before 1 --before-id 2")
        with patch("decision_loop.receipt.subprocess.run", return_value=partial):
            with self.assertRaisesRegex(NativeReceiptError, "incomplete history"):
                self.make_adapter().comments(ReceiptContext(WORKSPACE, ISSUE, LEAD, RUN, None))
