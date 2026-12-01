"""Exercise the normal CLI against an isolated v1 app, synthetic audio evidence and a native CLI fixture."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import shlex
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from decision_loop.checkpoint import Checkpoint
from decision_loop.__main__ import foreground_feedback
from decision_loop.feedback import record_feedback


class ConcurrentIntentTest(unittest.TestCase):
    def test_foreground_read_and_send_share_one_time_budget(self):
        transport = Mock()
        port = foreground_feedback(transport, "lead")
        with patch("decision_loop.__main__.monotonic", side_effect=[10, 22, 25]):
            port.call("get_decision", {})
            port.call("record_decision_feedback", {})
            with self.assertRaises(TimeoutError):
                port.call("get_decision", {})
        self.assertEqual([call.kwargs["timeout"] for call in transport.call_args_list], [15, 3])

    def test_foreground_stops_before_a_retry_that_exceeds_its_budget(self):
        for elapsed, expected_waits, expected_timeouts in ((11, [], [15]), (1, [5], [15, 9])):
            with self.subTest(elapsed=elapsed), TemporaryDirectory() as tmp:
                checkpoint = Checkpoint(Path(tmp) / "state.db", workspace_id="w", project_id="p",
                                        issue_id="i", checkpoint_id="k", caller_scope="lead")
                event = {"kind": "correction", "revision": 1, "decision_ids": ["decision"],
                         "subject_ref": {"task_id": "i", "unit_id": "k"},
                         "observed_at": "2026-12-01T10:00:00+08:00",
                         "payload": {"target_ref": "source", "text": "original evidence",
                                     "reason_codes": [], "evidence_refs": []}}
                now = 100
                transport = Mock()
                port = foreground_feedback(transport, "lead")

                def network_failure(name, arguments):
                    self.assertEqual((name, arguments), ("get_decision", {"decision_id": "decision"}))
                    nonlocal now
                    now += elapsed
                    raise OSError("transport_error")

                def wait(seconds):
                    nonlocal now
                    now += seconds

                transport.return_value.call.side_effect = network_failure
                with (patch("decision_loop.__main__.monotonic", side_effect=lambda: now),
                      patch("decision_loop.feedback.sleep", side_effect=wait, create=True) as sleep):
                    result = record_feedback(checkpoint, event, port)

                self.assertEqual((result["status"], result["reason"]), ("pending", "transport_error"))
                self.assertEqual([call.args[0] for call in sleep.call_args_list], expected_waits)
                self.assertEqual([call.kwargs["timeout"] for call in transport.call_args_list], expected_timeouts)

    def test_shared_document_writer_survives_restart_and_other_issues(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared.db"
            def writer(issue):
                return Checkpoint(path, workspace_id="w", project_id="p", issue_id=issue,
                                  checkpoint_id="check", caller_scope="knowledge")
            self.assertEqual(writer("one").reserve_document("bank", "case", "op1"), "op1")
            self.assertEqual(writer("two").reserve_document("bank", "case", "op2"), "op1")
            writer("two").release_document("bank", "case", "op2")
            self.assertEqual(writer("one").reserve_document("bank", "case", "op1"), "op1")
            writer("one").release_document("bank", "case", "op1")
            self.assertEqual(writer("two").reserve_document("bank", "case", "op2"), "op2")

    def test_first_claim_and_scope_isolation(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "shared.db"
            def work(scope):
                cp = Checkpoint(path, workspace_id="w", project_id="p", issue_id="i", checkpoint_id="k", caller_scope=scope)
                op, _ = cp.freeze("choose", "first", {"x": True})
                return op, cp.claim("choose", "first")
            with ThreadPoolExecutor(max_workers=6) as pool:
                results = list(pool.map(work, ["a"] * 9))
            self.assertEqual(len({x[0] for x in results}), 1)
            self.assertEqual(sum(x[1] for x in results), 1)
            other, won = work("b")
            self.assertTrue(won)
            self.assertNotEqual(other, results[0][0])


@unittest.skipUnless(os.name == "posix" and importlib.util.find_spec("decision_service")
                     and importlib.util.find_spec("fastmcp"), "use Decision Service's existing venv for the CLI contract")
class LocalContractTest(unittest.TestCase):
    def test_replay_adopt_alternate_failed_result_case_return_and_new_question(self):
        import uvicorn
        from decision_service.app import create_app
        from decision_service.settings import Settings
        tmp = Path(self.enterContext(TemporaryDirectory()))
        directory = tmp / ".multica" / "decision-loop"
        directory.mkdir(parents=True)
        ws, project, issue, lead, curator, run, parent = [str(uuid4()) for _ in range(7)]
        state_file = directory / "fixture.json"
        state_file.write_text(json.dumps({"issue": {"id": issue, "workspace_id": ws, "project_id": project},
            "project": {"id": project, "workspace_id": ws, "lead_type": "agent", "lead_id": lead},
            "knowledge": curator, "runs": [{"id": run, "agent_id": lead, "workspace_id": ws, "issue_id": issue,
                                            "trigger_comment_id": parent, "status": "running"}],
            "comments": [{"id": parent, "issue_id": issue, "parent_id": None, "type": "comment"}],
            "docs": {}, "ops": {}}))
        def state():
            return json.loads(state_file.read_text())

        calls = []
        def retrieve(req, banks, settings):
            self.assertEqual(banks, ["test-bank"])
            return {"banks": [{"bank_id": "test-bank", "status": "ok", "reason_code": None}],
                    "evidence": [{"bank_id": "test-bank", "document_id": doc} for doc in state()["docs"]]}
        def provider(body, evidence, settings):
            calls.append(body["request_id"])
            return {"status": "ok", "reason_codes": [], "model": {"status": "fixture"},
                    "answer": {"type": "choice", "choice": "replace" if evidence else "trim", "probabilities": []}}
        token = "mds_isolated-fixture"
        settings = Settings(db_path=tmp/"service.db", callers={token: {"caller_scope": "multica-agent-" + lead,
            "project_ids": [project], "bank_ids": ["test-bank"]}}, service_bank_ids=["test-bank"],
            default_banks={project: ["test-bank"]})
        app = create_app(settings, retrieve=retrieve, decide=provider)
        sock = self.enterContext(socket.socket())
        sock.bind(("127.0.0.1", 0))
        host, port = sock.getsockname()
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        def stop():
            server.should_exit = True
            thread.join(5)
        self.addCleanup(stop)
        deadline = time.monotonic() + 8
        while not server.started and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertTrue(server.started)
        fixture = Path(__file__).resolve().parent / "fixtures/decision_loop_host.py"
        cli = tmp / "multica-fixture"
        cli.write_text("#!/bin/sh\nexec " + shlex.join([sys.executable, str(fixture)]) + ' "$@"\n')
        cli.chmod(0o700)
        multica_url = "http://127.0.0.1:1"
        (directory/"config.json").write_text(json.dumps({"decision_mcp_url": f"http://{host}:{port}/mcp",
            "workspaces": {ws: {"server_url": multica_url, "knowledge_agent_id": curator,
                                "projects": {project: {"bank_id": "test-bank"}}}},
            "knowledge_stdio": {"command": sys.executable, "script": str(fixture)}}))
        env = {"PATH": os.defpath, "HOME": str(tmp), "MULTICA_SERVER_URL": multica_url,
               "MULTICA_CLI_PATH": str(cli), "MULTICA_TOKEN": "mat_fixture", "MULTICA_TASK_ID": run,
               "MULTICA_AGENT_ID": lead, "MULTICA_WORKSPACE_ID": ws, "DECISION_AGENT_TOKEN": token}
        recovery_package = tmp / "recovery-release"
        subprocess.run(["sh", "deployment/decision-loop/build-recovery.sh", str(recovery_package)],
                       cwd=fixture.parents[2], check=True, capture_output=True)

        def invoke(operation, payload, *, checkpoint="phase-1", caller=lead, caller_run=run, credential=token,
                   recovery_only=False, ok=True):
            entry = [str(recovery_package / "decision-loop.pyz")] if recovery_only else ["-m", "decision_loop"]
            proc = subprocess.run([sys.executable, "-B", *entry, operation, "--issue", issue,
                    "--checkpoint", checkpoint], input=json.dumps(payload), text=True, capture_output=True,
                    timeout=40, env={**env, "MULTICA_AGENT_ID": caller, "MULTICA_TASK_ID": caller_run, "DECISION_AGENT_TOKEN": credential},
                    cwd=fixture.parents[2])
            self.assertEqual(proc.returncode, 0 if ok else 2, (operation, proc.stdout, proc.stderr))
            return json.loads(proc.stdout)
        request = {"question_key": "speed", "question": "Which verified method first?", "context": {"target": 90},
                   "choices": [{"candidate_id": k, "description": k, "parameters": {}} for k in ("trim", "replace")]}
        first = invoke("choose", {"request": request})
        self.assertEqual((first["status"], first["candidate_id"]), ("suggested", "trim"), first)
        self.assertEqual(invoke("choose", {"request": request})["decision_id"], first["decision_id"])
        adoption = {"question_key": "speed", "candidate_id": "replace", "reason": "use original voice",
                    "evidence_refs": ["source:authorization"]}
        applied = invoke("apply", adoption, credential="")
        self.assertEqual(applied["receipt"]["status"], "posted", applied)
        self.assertEqual(applied["feedback"]["status"], "queued", applied)
        self.assertEqual(applied["feedback_resume"]["operation"], "flush")
        report = {"action_id": "produce", "target_version": "v1", "expected": "90%", "observed": "86%",
                  "outcome": "failure", "execution_status": "completed", "quality_status": "failed",
                  "evidence_refs": ["source:job"], "decision_id": first["decision_id"]}
        posted = invoke("report", report, credential="")
        self.assertEqual(posted["feedback"]["status"], "queued", posted)
        self.assertEqual(posted["receipt"]["knowledge"]["status"], "delivered", posted)
        comment = posted["receipt"]["comment_id"]
        target_run = posted["receipt"]["knowledge"]["run_id"]
        with sqlite3.connect(directory/"state.sqlite3") as db:
            old_intents = db.execute("SELECT count(*) FROM decision_loop_intents").fetchone()[0]
        old_comments = len(state()["comments"])
        old_calls = len(calls)
        for op, payload, checkpoint in (
            ("choose", {"request": request}, "fresh"),
            ("choose", {"request": dict(request, question_key="new-question")}, "phase-1"),
            ("apply", dict(adoption, question_key="new-question"), "phase-1"),
        ):
            refused = invoke(op, payload, checkpoint=checkpoint, recovery_only=True, ok=False)
            self.assertIn("no frozen legacy intent", refused["reason"])
        with sqlite3.connect(directory/"state.sqlite3") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM decision_loop_intents").fetchone()[0], old_intents)
        self.assertEqual(len(calls), old_calls)
        self.assertEqual(len(state()["comments"]), old_comments)
        no_application = invoke("report", dict(report, decision_id=None), checkpoint="fresh", recovery_only=True, ok=False)
        self.assertIn("no unique original checkpoint application receipt", no_application["reason"])
        wrong_version = invoke("report", dict(report, target_version="v2"), recovery_only=True, ok=False)
        self.assertIn("already binds another action or version", wrong_version["reason"])
        self.assertEqual(invoke("choose", {"request": request}, recovery_only=True)["decision_id"], first["decision_id"])
        self.assertEqual(invoke("apply", adoption, credential="", recovery_only=True)["receipt"]["comment_id"],
                         applied["receipt"]["comment_id"])
        recovered = invoke("report", report, recovery_only=True)
        self.assertEqual(recovered["receipt"]["comment_id"], comment)
        self.assertEqual(recovered["feedback"]["status"], "confirmed", recovered)
        self.assertEqual({row["kind"] for row in recovered["feedback_recovery"]["receipts"]},
                         {"application", "result"})
        self.assertEqual(len(state()["comments"]), old_comments)
        one = invoke("flush", {"event_id": applied["feedback"]["event_id"], "revision": 1}, recovery_only=True)
        self.assertEqual(one["status"], "confirmed", one)
        self.assertEqual(invoke("flush", {"revision": 1}, ok=False)["status"], "error")
        # Reconstruct a power loss after native post and before feedback was staged.
        # Change only this synthetic client ledger, while preserving the native objects.
        with sqlite3.connect(directory/"state.sqlite3") as db:
            db.execute("DELETE FROM decision_loop_intents WHERE kind='decision-feedback' AND json_extract(payload,'$.kind')='result'")
            db.execute("UPDATE decision_loop_intents SET result=NULL WHERE kind='outcome-observation'")
        count = len(state()["comments"])
        self.assertEqual(invoke("flush", {}, recovery_only=True)["status"], "confirmed")
        self.assertEqual(len(state()["comments"]), count)
        self.assertEqual(invoke("report", report)["receipt"]["comment_id"], comment)
        ledger = invoke("decision", {"decision_id": first["decision_id"]})
        events = {r["kind"]:r for r in ledger["feedback"]}
        self.assertEqual(events["application"]["payload"]["application_status"], "not_applied")
        self.assertEqual(events["result"]["payload"]["execution_status"], "completed")
        self.assertEqual(events["result"]["payload"]["quality_status"], "failed")
        with sqlite3.connect(directory/"state.sqlite3") as db:
            [raw_result] = db.execute("SELECT payload FROM decision_loop_intents WHERE kind='decision-feedback' "
                                      "AND json_extract(payload,'$.kind')='result'").fetchone()
        revision = json.loads(raw_result)
        event_id = revision.pop("event_id")
        revision.update(revision=2, supersedes_revision=1)
        rejected = invoke("revise", {**revision, "kind": "correction", "payload": {"target_ref": "new"}},
                          recovery_only=True, ok=False)
        self.assertIn("no frozen legacy feedback event", rejected["reason"])
        self.assertEqual(invoke("revise", revision, recovery_only=True)["event_id"], event_id)
        case = {"comment_id": comment, "case": {"intent_key": "observed-speed", "bank_id": "test-bank",
            "document_id": "original-speed-case", "mode": "create", "query": "speed limits",
            "addition": "Confirmed limit 86% with unchanged source. Keep result evidence."}}
        saved = invoke("case", case, caller=curator, caller_run=target_run, recovery_only=True)
        self.assertEqual(saved["status"], "confirmed", saved)
        self.assertEqual(saved["receipt"]["status"], "posted", saved)
        self.assertEqual(invoke("report", report)["receipt"]["knowledge"]["status"], "returned")
        read = invoke("case-read", {"document_id": "original-speed-case"}, caller=curator, caller_run=target_run)
        self.assertEqual(read["original_sha256"], saved["original_sha256"])
        self.assertEqual(invoke("case", case, caller=curator, caller_run=target_run)["receipt"]["comment_id"],
                         saved["receipt"]["comment_id"])
        second = invoke("choose", {"request": request}, checkpoint="phase-2")
        self.assertNotEqual(second["request_id"], first["request_id"])
        self.assertEqual(second["candidate_id"], "replace")
        self.assertEqual(second["record"]["retrieval"]["evidence"][0]["document_id"], "original-speed-case")
        self.assertEqual((len(calls), len(state()["ops"]), len(state()["runs"])), (2, 1, 2))
        # A decision frozen before cutover can acquire its first adoption and
        # result after cutover, but belongs to exactly one existing unit.
        first_late = invoke("apply", adoption, checkpoint="phase-2", recovery_only=True)
        self.assertEqual(first_late["receipt"]["status"], "posted")
        late_result = dict(report, decision_id=second["decision_id"], outcome="success", quality_status="passed")
        first_result = invoke("report", late_result, checkpoint="phase-2", recovery_only=True)
        self.assertEqual(first_result["feedback"]["status"], "confirmed")
        self.assertEqual(invoke("report", late_result, checkpoint="phase-2", recovery_only=True)["receipt"]["comment_id"],
                         first_result["receipt"]["comment_id"])
        orphan = invoke("report", late_result, checkpoint="fresh", recovery_only=True, ok=False)
        self.assertIn("application receipt", orphan["reason"])
        self.assertEqual(len(calls), 2)
        # A manual takeover during service unavailability cannot create a late new decision.
        absent = invoke("choose", {"request": request}, checkpoint="phase-3", credential="")
        self.assertEqual(absent["status"], "unavailable")
        manual = dict(adoption, manual_basis="project lead elects a reversible trial")
        receipt = invoke("apply", manual, checkpoint="phase-3", credential="")
        self.assertEqual(receipt["receipt"]["status"], "posted")
        retry = invoke("choose", {"request": request}, checkpoint="phase-3")
        self.assertEqual(retry["prior_application"]["selection"]["effective"], "replace")
        self.assertEqual(len(calls), 2)
        other = invoke("apply", dict(manual, candidate_id="trim"), checkpoint="phase-3", ok=False)
        self.assertEqual(other["status"], "error")
        manual_result = dict(late_result, decision_id=None)
        manual_return = invoke("report", manual_result, checkpoint="phase-3", recovery_only=True)
        self.assertEqual(manual_return["receipt"]["status"], "posted")
        self.assertNotIn("feedback", manual_return)
        self.assertEqual(invoke("report", manual_result, checkpoint="phase-3", recovery_only=True)["receipt"]["comment_id"],
                         manual_return["receipt"]["comment_id"])
        extra = invoke("report", dict(manual_result, target_version="new"), checkpoint="phase-3", recovery_only=True, ok=False)
        self.assertIn("another action or version", extra["reason"])
