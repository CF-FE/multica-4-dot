"""Exercise recovery across the original Multica receipt and v1 feedback boundaries."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from decision_loop.checkpoint import Checkpoint, canonical
from decision_loop.feedback import record_feedback
from decision_loop.workflow import _event, apply_route, choose, flush_feedback, report_result
from test_decision_loop_decision import ServiceFixture, decision_request
from test_decision_loop_receipt import ISSUE, LEAD, NOW, PROJECT, REPORT, WORKSPACE, MulticaFixture


class WorkflowMultica(MulticaFixture):
    def add_comment(self, context, key, content, steer_run_id=None):
        row = super().add_comment(context, key, content, steer_run_id)
        self.rows[-1].update(id=str(uuid4()), created_at=NOW)
        return {**row, **self.rows[-1]}


class WorkflowService(ServiceFixture):
    caller_scope = "multica-agent-" + LEAD

    def evaluate(self, body):
        super().evaluate(body)
        self.records[body["request_id"]]["decision_id"] = str(uuid4())
        return self.records[body["request_id"]]

    def call(self, name, args):
        if name == "get_decision":
            return self.get_decision(**args)
        assert name == "record_decision_feedback"
        for record in self.records.values():
            if record["decision_id"] in args["decision_ids"]:
                record["feedback"].append(dict(args, receipt_id=str(uuid4()), is_current=True))
        return {"received": True}


class WorkflowRecoveryTest(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.service = WorkflowService()
        self.native = WorkflowMultica()
        self.cp = Checkpoint(directory / "state.db", workspace_id=WORKSPACE, project_id=PROJECT,
                             issue_id=ISSUE, checkpoint_id="render-check", caller_scope=self.service.caller_scope)
        self.runtime = SimpleNamespace(checkpoint=self.cp, native=self.native, context=self.native.context)
        self.request = decision_request()
        self.adoption = {"question_key": self.request["question_key"], "candidate_id": "a",
                         "reason": "original evidence", "evidence_refs": ["artifact:route-check"]}

    def test_second_execution_is_rejected_before_native_comment(self):
        choice = choose(self.runtime, self.service, self.request)
        apply_route(self.runtime, self.adoption)
        report = dict(REPORT, decision_id=choice["decision_id"])
        first = report_result(self.runtime, report)
        self.assertEqual(first["receipt"]["status"], "posted")
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            report_result(self.runtime, dict(report, target_version="v3"))
        self.assertEqual(len(self.native.posts), 2)

    def test_flush_continues_after_legacy_conflict(self):
        choice = choose(self.runtime, self.service, self.request)
        apply_route(self.runtime, self.adoption)
        report = dict(REPORT, decision_id=choice["decision_id"])
        report_result(self.runtime, report)
        bad = dict(report, target_version="legacy-other-version")
        bad_key = canonical([bad["action_id"], bad["target_version"]])
        bad_id, _ = self.cp.freeze("outcome-observation", bad_key, bad)
        # Older clients could already have posted this other version.
        report_result(self.runtime, dict(REPORT, target_version=bad["target_version"]))
        status = flush_feedback(self.runtime, self.service)
        self.assertEqual(status["status"], "pending")
        self.assertIn(bad_id, status["unresolved_native"])
        self.assertEqual(len(self.service.get_decision(decision_id=choice["decision_id"])["feedback"]), 2)
        self.assertEqual(len(self.native.posts), 3)

    def test_flush_readbacks_retry_only_transport_errors_after_the_first_round(self):
        choice = choose(self.runtime, self.service, self.request)
        application = apply_route(self.runtime, self.adoption)["feedback"]
        outcome = report_result(self.runtime, dict(REPORT, decision_id=choice["decision_id"]))["feedback"]
        native_posts = len(self.native.posts)
        service_call = self.service.call
        timeline = []
        application_sends = []

        def call(name, args):
            if name == "get_decision":
                return service_call(name, args)
            timeline.append(("send", args["kind"]))
            if args["kind"] == "result":
                raise TimeoutError()
            application_sends.append(args)
            if len(application_sends) == 2:
                service_call(name, args)  # The second send commits before its response is lost.
            raise OSError("transport_error")

        self.service.call = call
        with patch("decision_loop.feedback.sleep", side_effect=lambda seconds: timeline.append(("wait", seconds)),
                   create=True):
            flushed = flush_feedback(self.runtime, self.service)

        by_event = {receipt["event_id"]: receipt for receipt in flushed["receipts"]}
        self.assertEqual(flushed["status"], "pending")
        self.assertEqual(by_event[application["event_id"]]["status"], "confirmed")
        self.assertEqual((by_event[outcome["event_id"]]["status"], by_event[outcome["event_id"]]["reason"]),
                         ("pending", "timeout"))
        self.assertEqual(timeline, [("send", "application"), ("send", "result"), ("wait", 5),
                                    ("send", "application"), ("wait", 10)])
        self.assertEqual(application_sends[0], application_sends[1])
        self.assertEqual(len(self.native.posts), native_posts)

    def test_late_recommendation_and_result_reuse_original_comments(self):
        self.service.submit_error = "timeout"
        uncertain = choose(self.runtime, self.service, self.request)
        self.assertEqual(uncertain["status"], "unknown")
        adoption = apply_route(self.runtime, dict(self.adoption, manual_basis="business must proceed"))
        self.assertIsNone(adoption["application"]["decision_id"])
        original_result = report_result(self.runtime, REPORT)
        self.service.submit_error = None
        completed = self.service.evaluate(self.service.posts[0])
        recovered = flush_feedback(self.runtime, self.service)
        self.assertEqual(recovered["status"], "confirmed")
        ledger = self.service.get_decision(decision_id=completed["decision_id"])["feedback"]
        self.assertEqual(len(ledger), 1)
        feedback = ledger[0]["payload"]
        self.assertEqual(feedback["application_status"], "not_applied")
        self.assertEqual(feedback["recommended_candidate_id"], feedback["effective_candidate_id"])
        backfill = report_result(self.runtime, dict(REPORT, decision_id=completed["decision_id"]))
        self.assertEqual(backfill["receipt"]["comment_id"], original_result["receipt"]["comment_id"])
        self.assertEqual(flush_feedback(self.runtime, self.service)["status"], "confirmed")
        self.assertEqual(len(self.native.posts), 2)

    def test_legacy_provisional_feedback_retains_event_identity_when_repaired(self):
        self.service.initial_status = "processing"
        pending = choose(self.runtime, self.service, self.request)
        self.assertEqual(pending["status"], "processing")
        adoption = apply_route(self.runtime, dict(self.adoption, manual_basis="business must proceed"))
        decision_id = pending["decision_id"]
        self.assertNotIn("feedback", adoption)
        old = _event(self.cp, decision_id, "application", NOW, "unknown",
                     {"application_status": "not_applied", "recommended_candidate_id": None,
                      "effective_candidate_id": "a", "reason_codes": [self.adoption["reason"]],
                      "evidence_refs": ["multica:comment:" + adoption["receipt"]["comment_id"]]})
        previous = record_feedback(self.cp, old)
        self.service.records[pending["request_id"]]["status"] = "complete"
        replay = flush_feedback(self.runtime, self.service)
        self.assertEqual(replay["status"], "confirmed")
        ledger = self.service.get_decision(decision_id=decision_id)["feedback"]
        self.assertEqual(len(ledger), 1)
        self.assertEqual(ledger[0]["event_id"], previous["event_id"])
        self.assertEqual((ledger[0]["revision"], ledger[0]["supersedes_revision"]), (2, 1))
        self.assertEqual(len(self.native.posts), 1)
