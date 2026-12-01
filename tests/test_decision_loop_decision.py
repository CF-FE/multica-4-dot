from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from decision_loop.checkpoint import Checkpoint
from decision_loop.decision import DecisionServiceError, DecisionServiceREST, decide, query_feedback


def digest(value):
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode()).hexdigest()


def decision_request(question_key="verification-order", **fields):
    return {
        "question_key": question_key,
        "question": "哪项检查先做？",
        "context": {"authorized": ["a", "b"], "evidence_refs": ["run://current"]},
        "choices": [
            {"candidate_id": "a", "description": "Check A", "parameters": {"limit": 1}},
            {"candidate_id": "b", "description": "Check B", "parameters": {"limit": 2}},
        ],
        **fields,
    }


class ServiceFixture:
    caller_scope = "role-one"

    def __init__(self):
        self.posts = []
        self.reads = []
        self.records = {}
        self.default_banks = []
        self.bank_states = {}
        self.submit_error = None
        self.known_rejection = False
        self.lose_response = False
        self.initial_status = "complete"

    def evaluate(self, body):
        self.posts.append(deepcopy(body))
        if self.submit_error:
            raise DecisionServiceError(self.submit_error, request_rejected=self.known_rejection)
        banks = body.get("bank_ids", self.default_banks if body["recall"] == "auto" else [])
        envelope = {"request": {**body, "bank_ids": banks}, "preset": None, "bank_ids": banks}
        if "bank_ids" in body:
            envelope["explicit_bank_ids"] = body["bank_ids"]
        reason = None
        if body["recall"] == "skip":
            reason = "recall_skipped"
        elif not banks:
            reason = "no_banks_selected" if "bank_ids" in body else "no_default_banks"
        bank_records = [
            {"bank_id": bank, "status": "skipped" if reason else self.bank_states.get(bank, "ok"),
             "reason_code": reason or ("hindsight_timeout" if self.bank_states.get(bank) == "failed" else None)}
            for bank in banks
        ]
        retrieval = {"status": "skipped" if reason else bank_records[0]["status"],
                     "reason_code": reason, "banks": bank_records, "evidence": []}
        choice = body["choices"][0]
        request_id = body["request_id"]
        self.records[request_id] = {
            "schema_version": 1, "request_id": request_id, "decision_id": "decision-" + request_id,
            "project_id": body["project_id"], "subject_ref": body["subject_ref"],
            "snapshot": body["snapshot"], "candidate_digest": digest(body["choices"]),
            "input_digest": digest(envelope), "status": self.initial_status, "disposition": "suggested",
            "answer": {"type": "choice", "choice": choice["candidate_id"]},
            "candidate_id": choice["candidate_id"], "parameters": choice["parameters"],
            "retrieval": retrieval, "feedback": [], "coverage": {"scope_complete": False},
        }
        if self.lose_response:
            raise DecisionServiceError("timeout")
        return deepcopy(self.records[request_id])

    def get_decision(self, *, request_id=None, decision_id=None):
        self.reads.append((request_id, decision_id))
        if request_id is None:
            request_id = next((key for key, row in self.records.items()
                               if row["decision_id"] == decision_id), None)
        if request_id not in self.records:
            raise DecisionServiceError("not_found", http_status=404)
        return deepcopy(self.records[request_id])


class DecisionTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "decisions.sqlite3"
        self.scope = dict(workspace_id="workspace", project_id="project", issue_id="issue",
                          checkpoint_id="point", caller_scope="role-one")
        self.checkpoint = Checkpoint(self.path, **self.scope)
        self.service = ServiceFixture()

    def test_zero_unique_and_fixed_routes_decide_locally(self):
        fixed = decide(self.checkpoint, self.service, decision_request(), fixed_candidate="b")
        self.assertEqual((fixed["reason_code"], fixed["candidate_id"]), ("fixed_rule", "b"))
        choices = decision_request()["choices"]
        choices[1]["metadata"] = {"executable": False}
        sole = decide(self.checkpoint, self.service, decision_request("unique", choices=choices))
        self.assertEqual((sole["reason_code"], sole["candidate_id"]), ("single_candidate", "a"))
        blocked = decide(self.checkpoint, self.service, decision_request("zero", choices=choices[1:]))
        self.assertEqual(blocked["status"], "no_candidate")
        with self.assertRaisesRegex(ValueError, "currently eligible"):
            decide(self.checkpoint, self.service, decision_request("fixed-blocked", choices=choices),
                   fixed_candidate="b")
        self.assertEqual((self.service.posts, self.service.reads), ([], []))

    def test_same_question_reads_original_across_checkpoint_reopen(self):
        first = decide(self.checkpoint, self.service, decision_request())
        self.assertEqual((first["status"], first["source"]), ("suggested", "submitted"))
        resumed = Checkpoint(self.path, **self.scope)
        second = decide(resumed, self.service, decision_request(recall="auto"))
        self.assertEqual((second["status"], second["source"]), ("suggested", "readback"))
        self.assertEqual(first["request_id"], second["request_id"])
        self.assertEqual(first["decision_id"], second["decision_id"])
        self.assertEqual(len(self.service.posts), 1)
        self.assertEqual(self.service.reads, [(first["request_id"], None)] * 2)
        body = self.service.posts[0]
        self.assertEqual(body["project_id"], "project")
        self.assertEqual(body["subject_ref"],
                         {"task_id": "issue", "unit_id": "point", "unit_id_source": "adapter"})

    def test_same_question_changed_candidate_parameters_conflict_without_contact(self):
        decide(self.checkpoint, self.service, decision_request())
        changed = decision_request()
        changed["choices"][0]["parameters"]["limit"] = 6
        with self.assertRaisesRegex(ValueError, "different input"):
            decide(self.checkpoint, self.service, changed)
        self.assertEqual(len(self.service.posts), 1)
        self.assertEqual(len(self.service.reads), 1)

    def test_new_question_preserves_service_recall_status_and_bank_selection(self):
        first = decide(self.checkpoint, self.service, decision_request())
        self.assertEqual(first["record"]["retrieval"]["reason_code"], "no_default_banks")
        self.assertNotIn("bank_ids", self.service.posts[0])

        self.service.default_banks = ["project-bank"]
        self.service.bank_states["project-bank"] = "failed"
        second = decide(self.checkpoint, self.service, decision_request("new-question"))
        self.assertNotEqual(first["request_id"], second["request_id"])
        self.assertEqual(second["status"], "suggested")
        self.assertEqual(second["record"]["retrieval"]["banks"], [
            {"bank_id": "project-bank", "status": "failed", "reason_code": "hindsight_timeout"},
        ])

        skipped = decide(self.checkpoint, self.service, decision_request("skip", recall="skip"))
        self.assertEqual(skipped["record"]["retrieval"]["reason_code"], "recall_skipped")
        self.assertEqual(skipped["record"]["retrieval"]["banks"], [])

        scoped = decide(self.checkpoint, self.service, decision_request("scoped", bank_ids=["shared"]))
        self.assertEqual(self.service.posts[-1]["bank_ids"], ["shared"])
        self.assertEqual(scoped["record"]["retrieval"]["banks"][0]["bank_id"], "shared")

    def test_service_prohibits_bank_scope_without_fallback(self):
        self.service.submit_error = "forbidden_scope"
        result = decide(self.checkpoint, self.service, decision_request(bank_ids=["other-project"]))
        self.assertEqual((result["status"], result["reason_code"]), ("denied", "forbidden_scope"))
        self.assertEqual(len(self.service.posts), 1)
        self.assertEqual(self.service.reads, [])

    def test_known_rejection_can_resume_once_after_permissions_change(self):
        request = decision_request(bank_ids=["project-bank"])
        self.service.submit_error = "forbidden_scope"
        self.service.known_rejection = True
        denied = decide(self.checkpoint, self.service, request)
        self.assertEqual((denied["status"], denied["reason_code"]), ("denied", "forbidden_scope"))

        self.service.submit_error = None

        def resume():
            return decide(Checkpoint(self.path, **self.scope), self.service, request)

        with ThreadPoolExecutor(max_workers=2) as workers:
            replies = list(workers.map(lambda _: resume(), range(2)))
        adopted = resume()
        self.assertEqual((adopted["status"], adopted["request_id"]), ("suggested", denied["request_id"]))
        self.assertTrue(all(reply["request_id"] == denied["request_id"] for reply in replies))
        self.assertEqual(len(self.service.posts), 2)
        self.assertEqual(self.service.posts[0], self.service.posts[1])

    def test_known_rejection_remains_read_only_after_a_manual_route_is_frozen(self):
        request = decision_request()
        self.service.submit_error = "forbidden_scope"
        self.service.known_rejection = True
        denied = decide(self.checkpoint, self.service, request)
        self.checkpoint.freeze("decision-loop-application-v1", request["question_key"], {"effective": "b"})
        self.service.submit_error = None

        result = decide(Checkpoint(self.path, **self.scope), self.service, request)

        self.assertEqual((result["status"], result["request_id"]), ("denied", denied["request_id"]))
        self.assertEqual(len(self.service.posts), 1)

    def test_timeout_during_retry_does_not_reuse_the_previous_rejection(self):
        request = decision_request()
        self.service.submit_error = "forbidden_scope"
        self.service.known_rejection = True
        denied = decide(self.checkpoint, self.service, request)
        self.service.submit_error = "timeout"
        self.service.known_rejection = False
        timed_out = decide(Checkpoint(self.path, **self.scope), self.service, request)
        self.service.submit_error = None
        recalled = decide(Checkpoint(self.path, **self.scope), self.service, request)

        self.assertEqual((timed_out["status"], timed_out["submit_error_code"]), ("unknown", "timeout"))
        self.assertEqual((recalled["status"], recalled["request_id"]), ("unknown", denied["request_id"]))
        self.assertEqual(len(self.service.posts), 2)

    def test_ambiguous_authentication_error_leaves_the_claim_read_only(self):
        self.service.submit_error = "unauthenticated"
        denied = decide(self.checkpoint, self.service, decision_request())
        self.assertEqual(denied["status"], "denied")
        self.service.submit_error = None

        result = decide(Checkpoint(self.path, **self.scope), self.service, decision_request())

        self.assertEqual((result["status"], result["request_id"]), ("unknown", denied["request_id"]))
        self.assertEqual(len(self.service.posts), 1)

    def test_scope_from_checkpoint_and_service_configuration(self):
        with self.assertRaisesRegex(ValueError, "invalid decision request fields"):
            decide(self.checkpoint, self.service, decision_request(project_id="other-project"))
        self.service.caller_scope = "other-role"
        result = decide(self.checkpoint, self.service, decision_request())
        self.assertEqual((result["status"], result["reason_code"]), ("denied", "caller_scope_mismatch"))
        self.assertEqual((self.service.posts, self.service.reads), ([], []))

    def test_timeout_and_processing_reconcile_without_second_post(self):
        self.service.lose_response = True
        self.service.initial_status = "processing"
        first = decide(self.checkpoint, self.service, decision_request())
        self.assertEqual((first["status"], first["submit_error_code"]), ("processing", "timeout"))
        self.service.records[first["request_id"]]["status"] = "complete"
        readback = decide(Checkpoint(self.path, **self.scope), self.service, decision_request())
        self.assertEqual((readback["status"], readback["request_id"]), ("suggested", first["request_id"]))
        self.assertEqual(len(self.service.posts), 1)
        self.assertEqual(self.service.reads, [(first["request_id"], None)] * 2)

    def test_unconfirmed_submission_remains_read_only_if_service_has_no_record(self):
        self.service.submit_error = "timeout"
        first = decide(self.checkpoint, self.service, decision_request())
        second = decide(Checkpoint(self.path, **self.scope), self.service, decision_request())
        self.assertEqual((first["status"], first["reason_code"], first["submit_error_code"]),
                         ("unknown", "not_found", "timeout"))
        self.assertEqual((second["status"], second["request_id"]), ("unknown", first["request_id"]))
        self.assertEqual(len(self.service.posts), 1)

    def test_crash_after_claim_and_before_transport_leaves_request_unconfirmed(self):
        class InterruptedSender(ServiceFixture):
            def evaluate(self, body):
                raise SystemExit("stopped before HTTP")

        with self.assertRaisesRegex(SystemExit, "before HTTP"):
            decide(self.checkpoint, InterruptedSender(), decision_request())
        resumed = Checkpoint(self.path, **self.scope)
        result = decide(resumed, self.service, decision_request())
        self.assertEqual((result["status"], result["reason_code"]), ("unknown", "not_found"))
        self.assertEqual(self.service.posts, [])
        self.assertEqual(self.service.reads, [(result["request_id"], None)])

    def test_service_input_conflict_is_not_a_usable_recommendation(self):
        class ChangedBankMapping(ServiceFixture):
            def evaluate(self, body):
                super().evaluate(body)
                # The historical row can match when read against its old resolved banks.
                raise DecisionServiceError("input_conflict", http_status=409)

        service = ChangedBankMapping()
        result = decide(self.checkpoint, service, decision_request())
        replay = decide(Checkpoint(self.path, **self.scope), service, decision_request())
        for receipt in (result, replay):
            self.assertEqual((receipt["status"], receipt["reason_code"]), ("conflict", "input_conflict"))
            self.assertNotIn("candidate_id", receipt)
        self.assertEqual(len(service.posts), 1)
        self.assertEqual(service.reads, [(result["request_id"], None)] * 2)

    def test_readback_requires_exact_candidate_parameters_and_digests(self):
        first = decide(self.checkpoint, self.service, decision_request())
        record = self.service.records[first["request_id"]]
        for field, bad, reason in (
            ("parameters", {"limit": True}, "selected_candidate_mismatch"),
            ("candidate_digest", "bad-choices", "decision_snapshot_mismatch"),
            ("input_digest", "bad-input", "decision_input_mismatch"),
            ("snapshot", {}, "decision_snapshot_mismatch"),
        ):
            with self.subTest(field=field):
                original = record[field]
                record[field] = bad
                replay = decide(self.checkpoint, self.service, decision_request())
                self.assertEqual((replay["status"], replay["reason_code"]), ("stale", reason))
                self.assertNotIn("candidate_id", replay)
                record[field] = original

    def test_feedback_readback_checks_original_checkpoint_and_returns_revision_ledger(self):
        first = decide(self.checkpoint, self.service, decision_request())
        record = self.service.records[first["request_id"]]
        record["feedback"] = [{"event_id": "feedback", "revision": 2, "is_current": True}]
        for lookup in ({"request_id": first["request_id"]}, {"decision_id": first["decision_id"]}):
            feedback = query_feedback(self.checkpoint, self.service, **lookup)
            self.assertEqual((feedback["status"], feedback["feedback"], feedback["coverage"]),
                             ("found", record["feedback"], record["coverage"]))
        other = Checkpoint(self.path, **{**self.scope, "issue_id": "other"})
        wrong = query_feedback(other, self.service, decision_id=first["decision_id"])
        self.assertEqual((wrong["status"], wrong["reason_code"]), ("stale", "decision_binding_mismatch"))
        self.assertEqual(len(self.service.posts), 1)


class DecisionRESTTest(unittest.TestCase):
    def test_uses_role_bearer_on_v1_paths_and_does_not_follow_redirects(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.respond()

            def do_POST(self):
                self.respond()

            def respond(self):
                payload = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                requests.append((self.command, self.path, self.headers["Authorization"], payload))
                if self.path.endswith("/redirect"):
                    self.send_response(302)
                    self.send_header("Location", "/different-origin")
                    self.end_headers()
                elif self.path.endswith("/missing"):
                    self.send_response(404)
                    self.end_headers()
                    self.wfile.write(b'{"error":{"code":"not_found"}}')
                elif payload in (b'{"scenario":"structured_denial"}', b'{"scenario":"gateway_denial"}'):
                    self.send_response(403)
                    self.end_headers()
                    if payload == b'{"scenario":"structured_denial"}':
                        self.wfile.write(b'{"error":{"code":"forbidden_scope"}}')
                else:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"ok":true}')

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            client = DecisionServiceREST(f"http://127.0.0.1:{server.server_port}/decision-service",
                                         "synthetic-token", caller_scope="role-one")
            self.assertEqual(client.evaluate({"question": "选哪条？"}), {"ok": True})
            self.assertEqual(client.get_decision(request_id="q&request_id=x"), {"ok": True})
            self.assertEqual(client.call("record_decision_feedback", {"revision": 1}), {"ok": True})
            self.assertEqual(client.call("get_decision", {"decision_id": "missing"}),
                             {"error": {"code": "not_found"}})
            with self.assertRaisesRegex(DecisionServiceError, "http_error"):
                client.get_decision(decision_id="redirect")
            for scenario, rejected in (("structured_denial", True), ("gateway_denial", False)):
                with self.subTest(scenario=scenario):
                    with self.assertRaisesRegex(DecisionServiceError, "forbidden_scope") as error:
                        client.evaluate({"scenario": scenario})
                    self.assertIs(error.exception.request_rejected, rejected)
        finally:
            server.shutdown()
            worker.join()
            server.server_close()

        self.assertEqual([(method, path) for method, path, _, _ in requests], [
            ("POST", "/decision-service/v1/decisions/evaluate"),
            ("GET", "/decision-service/v1/decisions?request_id=q%26request_id%3Dx"),
            ("POST", "/decision-service/v1/decision-feedback"),
            ("GET", "/decision-service/v1/decisions/missing"),
            ("GET", "/decision-service/v1/decisions/redirect"),
            ("POST", "/decision-service/v1/decisions/evaluate"),
            ("POST", "/decision-service/v1/decisions/evaluate"),
        ])
        self.assertTrue(all(auth == "Bearer synthetic-token" for _, _, auth, _ in requests))
        self.assertEqual(json.loads(requests[0][3]), {"question": "选哪条？"})
