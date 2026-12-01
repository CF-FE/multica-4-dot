from asyncio import run
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import call, patch

from decision_loop.checkpoint import Checkpoint, canonical
from decision_loop.feedback import (
    DecisionFeedbackPort, KnowledgeCasePort, get_feedback, publish_case, recall_cases, record_feedback, retry_feedback,
)
from deployment.hindsight import knowledge_project_memory as memory


class CheckpointTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.state_path = Path(directory) / "state.sqlite3"
        self.checkpoint = self.open_checkpoint()

    def open_checkpoint(self):
        return Checkpoint(self.state_path, workspace_id="workspace", project_id="project",
                          issue_id="issue", checkpoint_id="checkpoint", caller_scope="executor")


class DecisionService:
    def __init__(self):
        self.events = []
        self.reads = 0
        self.writes = 0
        self.lose_response = False

    def call(self, name, args):
        if name == "get_decision":
            self.reads += 1
            return {"decision_id": "d-1", "project_id": "project", "feedback": deepcopy(self.events),
                    "subject_ref": {"task_id": "issue", "unit_id": "checkpoint"},
                    "coverage": {"result": {"received": int(bool(self.events))}}}
        self.assert_feedback_tool(name)
        self.writes += 1
        receipt = {"receipt_id": f"receipt-{self.writes}", "event_id": args["event_id"],
                   "revision": args["revision"], "received": True, "duplicate": False}
        self.events.append({**args, "receipt_id": receipt["receipt_id"], "is_current": True})
        if self.lose_response:
            raise TimeoutError("injected lost acknowledgement")
        return receipt

    @staticmethod
    def assert_feedback_tool(name):
        if name != "record_decision_feedback":
            raise AssertionError(name)


def result_event():
    observed_at = "2026-11-30T12:00:00+08:00"
    execution_ref = {"source": "multica", "ids": {"run_id": "run-1"}}
    return {
        "kind": "result", "decision_ids": ["d-1"], "revision": 1,
        "observed_at": observed_at, "execution_state": "ended", "execution_ref": execution_ref,
        "subject_ref": {"task_id": "issue", "unit_id": "checkpoint", "unit_id_source": "adapter"},
        "coverage_observation": {
            "observed_at": observed_at, "scope_ref": "issue", "scope_complete": False,
            "units": [{"unit_id": "checkpoint", "execution_ref": execution_ref, "state": "ended",
                       "expects_result": True}],
        },
        "payload": {"execution_status": "completed", "quality_status": "pending",
                    "evidence_refs": ["issue#observed"], "result_refs": ["artifact://run-1"]},
    }


class FeedbackTests(CheckpointTest):
    def setUp(self):
        super().setUp()
        self.service = DecisionService()
        self.port = DecisionFeedbackPort("executor", self.service.call)

    def test_lost_feedback_response_is_reconciled_by_event_and_revision(self):
        event = result_event()
        self.service.lose_response = True
        queued = record_feedback(self.checkpoint, event)
        self.assertEqual(queued["status"], "queued")
        first = record_feedback(self.checkpoint, event, self.port)
        self.assertEqual(first["status"], "pending")
        self.assertEqual(first["reason"], "timeout")
        resumed = self.open_checkpoint()
        self.assertEqual(retry_feedback(resumed, queued["event_id"], 1), first)
        second = retry_feedback(resumed, queued["event_id"], 1, self.port)
        self.assertEqual(second["status"], "confirmed")
        self.assertEqual(second["event_id"], queued["event_id"])
        self.assertEqual(self.service.writes, 1)
        readback = get_feedback(self.checkpoint, "d-1", self.port)
        self.assertEqual(readback["feedback"][0]["event_id"], second["event_id"])
        self.assertEqual(readback["coverage"]["result"]["received"], 1)

    def test_retry_of_frozen_event_keeps_protocol_failures_without_private_text(self):
        reads = 0

        def failed(name, args):
            nonlocal reads
            if name == "get_decision":
                reads += 1
                if reads == 2:
                    raise OSError("timeout")
                if reads >= 3:
                    raise OSError("unsafe transport details")
                return self.service.call(name, args)
            return {"error": {"code": "unavailable", "message": "unsafe provider details"}}

        queued = record_feedback(self.checkpoint, result_event())
        port = DecisionFeedbackPort("executor", failed)
        first = retry_feedback(self.checkpoint, queued["event_id"], 1, port)
        self.assertEqual((first["status"], first["reason"], first["submit_error_code"]),
                         ("pending", "timeout", "unavailable"))
        with patch("decision_loop.feedback.sleep") as wait:
            second = retry_feedback(self.open_checkpoint(), queued["event_id"], 1, port)
        self.assertEqual(wait.call_args_list, [call(5), call(10)])
        self.assertEqual(reads, 5)
        self.assertEqual(second["reason"], "transport_error")
        self.assertNotIn("unsafe", json.dumps([first, second]))
        self.assertEqual(retry_feedback(self.checkpoint, queued["event_id"], 1), second)

    def test_transient_lost_ack_waits_and_confirms_without_second_write(self):
        trace = []

        def lose_ack(name, args):
            trace.append(name)
            response = self.service.call(name, args)
            if name == "record_decision_feedback":
                raise OSError("transport_error")
            return response

        queued = record_feedback(self.checkpoint, result_event())
        with patch("decision_loop.feedback.sleep", side_effect=lambda delay: trace.append(delay)):
            result = retry_feedback(self.checkpoint, queued["event_id"], 1,
                                    DecisionFeedbackPort("executor", lose_ack))
        self.assertEqual(trace, ["get_decision", "record_decision_feedback", 5, "get_decision"])
        self.assertEqual((result["event_id"], result["revision"], result["receipt_id"]),
                         (queued["event_id"], 1, "receipt-1"))
        self.assertEqual(result["status"], "confirmed")

    def test_transport_retry_stops_on_authorization_failure(self):
        reads = iter([OSError("transport_error"), {"error": {"code": "forbidden_scope"}}])

        def read(name, args):
            self.assertEqual(name, "get_decision")
            response = next(reads)
            if isinstance(response, OSError):
                raise response
            return response

        with patch("decision_loop.feedback.sleep") as wait:
            result = record_feedback(self.checkpoint, result_event(), DecisionFeedbackPort("executor", read))
        wait.assert_called_once_with(5)
        self.assertEqual((result["status"], result["reason"]), ("rejected", "forbidden_scope"))

    def test_feedback_acknowledgement_needs_matching_ledger_readback(self):
        queued = record_feedback(self.checkpoint, result_event())

        def ack_only(name, args):
            if name == "get_decision":
                return self.service.call(name, args)
            return {"received": True, "event_id": args["event_id"], "revision": args["revision"],
                    "receipt_id": "acknowledged-only"}

        event_id = queued["event_id"]
        pending = retry_feedback(self.checkpoint, event_id, 1, DecisionFeedbackPort("executor", ack_only))
        self.assertEqual((pending["status"], pending["reason"]), ("pending", "feedback_not_yet_visible"))
        self.assertNotIn("receipt_id", pending)

        def malformed_ack(name, args):
            if name == "get_decision":
                return self.service.call(name, args)
            return {"received": True, "event_id": "another-event", "revision": args["revision"]}

        pending = retry_feedback(self.checkpoint, event_id, 1, DecisionFeedbackPort("executor", malformed_ack))
        self.assertEqual((pending["status"], pending["reason"]), ("pending", "invalid_response"))

    def test_late_transport_failure_preserves_concurrent_confirmation(self):
        entered, release = Event(), Event()
        queued = record_feedback(self.checkpoint, result_event())
        event_id = queued["event_id"]

        def slow(name, args):
            if name == "get_decision":
                return self.service.call(name, args)
            entered.set()
            if not release.wait(5):
                raise AssertionError("concurrent confirmation was not released")
            raise OSError("timeout")

        with ThreadPoolExecutor(max_workers=1) as pool:
            slow_port = DecisionFeedbackPort("executor", slow)
            pending = pool.submit(retry_feedback, self.open_checkpoint(), event_id, 1, slow_port)
            try:
                self.assertTrue(entered.wait(5))
                confirmed = retry_feedback(self.checkpoint, event_id, 1, self.port)
                self.assertEqual(confirmed["status"], "confirmed")
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=5), confirmed)
        self.assertEqual(retry_feedback(self.open_checkpoint(), event_id, 1), confirmed)
        self.assertEqual(self.service.writes, 1)

    def supersede(self, queued):
        return self.checkpoint.save_feedback_attempt(
            canonical([queued["event_id"], queued["revision"]]), dict(queued, status="superseded"),
        )

    def test_superseded_revision_is_read_only_and_accepts_its_exact_late_receipt(self):
        event = result_event()
        queued = record_feedback(self.checkpoint, event)
        event_id = queued["event_id"]
        event.update(revision=2, supersedes_revision=1)
        event["payload"]["quality_status"] = "passed"
        current = record_feedback(self.checkpoint, event, self.port)
        self.assertEqual((current["event_id"], current["revision"], current["status"]),
                         (event_id, 2, "confirmed"))
        superseded = self.supersede(queued)
        self.assertEqual(retry_feedback(self.open_checkpoint(), event_id, 1, self.port), superseded)
        self.assertEqual(self.service.writes, 1)

        # The older revision may have arrived from a previous attempt after the
        # newer revision was recorded. Its own receipt is still recoverable.
        frozen = self.checkpoint.entry("decision-feedback", canonical([event_id, 1]))["input"]
        self.service.events.append(dict(frozen, receipt_id="receipt-original", is_current=False))
        late = retry_feedback(self.open_checkpoint(), event_id, 1, self.port)
        self.assertEqual((late["status"], late["receipt_id"], late["is_current"]),
                         ("confirmed", "receipt-original", False))
        self.assertEqual(self.supersede(queued), late)
        self.assertEqual(retry_feedback(self.open_checkpoint(), event_id, 2), current)
        self.assertEqual(self.service.writes, 1)

    def test_superseding_during_the_first_read_prevents_a_send(self):
        queued = record_feedback(self.checkpoint, result_event())

        def late_readback(name, args):
            self.assertEqual(name, "get_decision")
            self.supersede(queued)
            return self.service.call(name, args)

        receipt = retry_feedback(self.open_checkpoint(), queued["event_id"], 1,
                                 DecisionFeedbackPort("executor", late_readback))
        self.assertEqual(receipt["status"], "superseded")
        self.assertEqual(self.service.writes, 0)

    def test_late_transport_failure_preserves_superseded_revision(self):
        sending, release = Event(), Event()
        queued = record_feedback(self.checkpoint, result_event())
        event_id = queued["event_id"]

        def slow(name, args):
            if name == "get_decision":
                return self.service.call(name, args)
            sending.set()
            if not release.wait(5):
                raise AssertionError("concurrent superseding was not released")
            raise TimeoutError

        with ThreadPoolExecutor(max_workers=1) as pool:
            slow_port = DecisionFeedbackPort("executor", slow)
            pending = pool.submit(retry_feedback, self.open_checkpoint(), event_id, 1, slow_port)
            try:
                self.assertTrue(sending.wait(5))
                superseded = self.supersede(queued)
                self.assertEqual(superseded["status"], "superseded")
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=5), superseded)
        self.assertEqual(retry_feedback(self.open_checkpoint(), event_id, 1), superseded)

    def test_frozen_retry_requires_original_checkpoint_scope(self):
        queued = record_feedback(self.checkpoint, result_event())
        foreign = Checkpoint(self.state_path, workspace_id="workspace", project_id="project",
                             issue_id="other-issue", checkpoint_id="checkpoint", caller_scope="executor")
        with self.assertRaisesRegex(ValueError, "unknown feedback revision"):
            retry_feedback(foreign, queued["event_id"], 1, self.port)
        self.assertEqual(self.service.reads, 0)

    def test_late_verification_reuses_event_id_and_sends_full_revision(self):
        event = result_event()
        initial = record_feedback(self.checkpoint, event, self.port)
        event["revision"] = 2
        event["supersedes_revision"] = 1
        event["payload"]["quality_status"] = "passed"
        revised = record_feedback(self.checkpoint, event, self.port)
        self.assertEqual(revised["status"], "confirmed")
        self.assertEqual(initial["event_id"], revised["event_id"])
        self.assertEqual(self.service.events[-1]["execution_ref"], event["execution_ref"])

    def test_rejects_a_different_executor_before_any_service_call(self):
        port = DecisionFeedbackPort("coordinator", self.service.call)
        with self.assertRaisesRegex(ValueError, "scope"):
            record_feedback(self.checkpoint, result_event(), port)
        self.assertEqual(self.service.reads, 0)
        self.assertEqual(self.service.writes, 0)

    def test_same_revision_rejects_different_facts(self):
        event = result_event()
        record_feedback(self.checkpoint, event)
        event["payload"]["quality_status"] = "failed"
        with self.assertRaisesRegex(ValueError, "already frozen"):
            record_feedback(self.checkpoint, event, self.port)
        self.assertEqual(self.service.writes, 0)

    def test_application_and_sourced_correction_are_distinct_kimi_events(self):
        def kimi_tool(name, arguments):
            if name != "get_decision":
                self.assertEqual(set(arguments), {"event_json"})
                arguments = json.loads(arguments["event_json"])
            return self.service.call(name, arguments)

        port = DecisionFeedbackPort("executor", kimi_tool, event_json=True)
        application = result_event()
        application.update(kind="application", payload={
            "application_status": "applied", "recommended_candidate_id": "ordered-check",
            "effective_candidate_id": "ordered-check", "reason_codes": [],
            "evidence_refs": ["issue#application"],
        })
        correction = {
            "kind": "correction", "decision_ids": ["d-1"], "revision": 1,
            "subject_ref": application["subject_ref"], "observed_at": application["observed_at"],
            "payload": {"target_ref": "decision://d-1", "text": "Use the current acceptance threshold.",
                        "reason_codes": ["corrected_threshold"], "evidence_refs": ["issue#criterion"]},
        }
        applied = record_feedback(self.checkpoint, application, port)
        corrected = record_feedback(self.checkpoint, correction, port)
        self.assertEqual((applied["status"], corrected["status"]), ("confirmed", "confirmed"))
        self.assertNotEqual(applied["event_id"], corrected["event_id"])
        self.assertEqual([row["kind"] for row in self.service.events], ["application", "correction"])

    def test_a_same_project_other_issue_decision_cannot_receive_feedback(self):
        def different_issue(name, args):
            result = self.service.call(name, args)
            if name == "get_decision":
                result["subject_ref"]["task_id"] = "other-issue"
            return result

        port = DecisionFeedbackPort("executor", different_issue)
        feedback = record_feedback(self.checkpoint, result_event(), port)
        self.assertEqual(feedback["reason"], "decision_readback_unverified")
        self.assertEqual(self.service.writes, 0)


class KnowledgeService:
    def __init__(self):
        self.tools = {}
        self.documents = {}
        self.operations = {}
        self.writes = []
        self.lose_response = False
        memory.bind(self, lambda: memory.Scope("issue", "project", "project-bank"), self.upstream)

    def tool(self, function):
        self.tools[function.__name__] = function
        return function

    def call(self, tool, args):
        return run(self.tools[tool](**args))

    async def upstream(self, tool, args, timeout):
        del timeout
        doc = args.get("document_id")
        bank = args["bank_id"]
        target = (bank, doc)
        operation = args.get("operation_id")
        if tool == "recall":
            return {"results": [{"document_id": key} for b, key in self.documents if b == bank]}, False
        if tool == "get_document":
            if target not in self.documents:
                return {"error": f"Document '{doc}' not found"}, True
            return self.documents[target], False
        if tool == "get_operation":
            return {"operation_id": operation, "status": self.operations.get(operation, "not_found")}, False
        if tool != "retain":
            raise AssertionError(tool)
        self.writes.append(args)
        self.operations[operation] = "completed"
        self.documents[target] = {"id": doc, "bank_id": bank, "original_text": args["content"],
                                  "document_metadata": args["metadata"], "tags": args["tags"]}
        if self.lose_response:
            raise TimeoutError("upstream persisted the original but the reply was lost")
        return {"operation_id": operation, "status": "accepted"}, False


class KnowledgeCaseTests(CheckpointTest):
    def setUp(self):
        super().setUp()
        self.knowledge = KnowledgeService()
        self.port = KnowledgeCasePort("project", "issue", "project-bank", self.knowledge.call)
        self.case = {
            "intent_key": "failed-check-observation",
            "bank_id": "project-bank",
            "document_id": "stable-case",
            "mode": "create",
            "query": "version 2 acceptance failed",
            "addition": "Version 2 ended but the measured result missed the acceptance criterion.",
            "source_ref": "issue#failed-run",
        }

    def test_no_decision_required_and_lost_response_reads_original_document(self):
        self.knowledge.lose_response = True
        queued = publish_case(self.checkpoint, self.case)
        self.assertEqual(queued["status"], "queued")
        pending = publish_case(self.checkpoint, self.case, self.port)
        self.assertEqual(pending["status"], "pending")
        confirmed = publish_case(self.open_checkpoint(), self.case, self.port)
        self.assertEqual(confirmed["status"], "confirmed")
        self.assertEqual(confirmed["operation_id"], queued["operation_id"])
        self.assertEqual(confirmed["case_ref"], {"bank_id": "project-bank", "document_id": "stable-case"})
        self.assertEqual(len(self.knowledge.writes), 1)
        recall = recall_cases(self.port, "project-bank", "compare another test outcome")
        self.assertEqual(recall["case_refs"], [confirmed["case_ref"]])

    def test_existing_exact_evidence_emits_reference_without_retain(self):
        self.knowledge.documents["project-bank", "stable-case"] = {
            "id": "stable-case", "bank_id": "project-bank", "original_text": self.case["addition"],
        }
        result = publish_case(self.checkpoint, self.case, self.port)
        self.assertEqual(result["status"], "already_covered")
        self.assertEqual(self.knowledge.writes, [])

    def test_existing_original_is_updated_by_id_and_mismatched_digest_does_not_write(self):
        self.knowledge.documents["project-bank", "stable-case"] = {
            "id": "stable-case", "bank_id": "project-bank", "original_text": "Earlier observations",
            "tags": ["keep"],
        }
        self.case.update(mode="append", expected_sha256="0" * 64)
        self.assertEqual(publish_case(self.checkpoint, self.case, self.port)["status"], "needs_review")
        self.assertEqual(self.knowledge.writes, [])
        self.case.update(intent_key="reviewed-current-original",
                         expected_sha256=sha256(b"Earlier observations").hexdigest())
        result = publish_case(self.checkpoint, self.case, self.port)
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(self.knowledge.writes[0]["content"], "Earlier observations\n\n" + self.case["addition"])
        self.assertEqual(self.knowledge.writes[0]["tags"], ["keep"])

    def test_pending_operation_does_not_submit_again(self):
        self.knowledge.lose_response = True
        pending = publish_case(self.checkpoint, self.case, self.port)
        self.knowledge.operations[pending["operation_id"]] = "running"
        resumed = publish_case(self.open_checkpoint(), self.case, self.port)
        self.assertEqual(resumed["operation_status"], "running")
        self.assertEqual(len(self.knowledge.writes), 1)

    def test_unreviewed_recall_hit_prevents_creating_parallel_document(self):
        self.knowledge.documents["project-bank", "related-case"] = {
            "id": "related-case", "bank_id": "project-bank", "original_text": "Earlier observation",
        }
        result = publish_case(self.checkpoint, self.case, self.port)
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["case_refs"], [{"bank_id": "project-bank", "document_id": "related-case"}])
        self.assertEqual(self.knowledge.writes, [])

    def test_cross_bank_case_can_be_referenced_using_read_access(self):
        self.knowledge.documents["multica-4-dot", "stable-case"] = {
            "id": "stable-case", "bank_id": "multica-4-dot", "original_text": self.case["addition"],
        }
        self.case["bank_id"] = "multica-4-dot"
        with self.assertRaisesRegex(ValueError, "original Issue's bank"):
            publish_case(self.checkpoint, self.case, self.port)
        self.case["mode"] = "reference"
        self.assertEqual(publish_case(self.checkpoint, self.case, self.port)["status"], "already_covered")
        self.assertEqual(self.knowledge.writes, [])
