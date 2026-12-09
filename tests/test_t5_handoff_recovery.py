"""Exercise the candidate Dot CLI against disposable gateway and mailbox databases.

Run from the repository root with the sibling task-mailbox-mcp and decision-service
checkouts: python3 -B -m unittest discover -s tests -p test_t5_handoff_recovery.py -v
"""
import asyncio
from contextlib import asynccontextmanager, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from uuid import UUID

REPO = Path(__file__).resolve().parents[1]
IMPORTS = (REPO / "mcp", REPO / "mcp/tests", REPO.parent / "task-mailbox-mcp",
           REPO.parent / "decision-service/src", REPO / "tests")
sys.path[:0] = [str(path) for path in IMPORTS]

from mailbox_store import Store
from multica_backend.gateway import Gateway, Instance, Workspace
from test_audit_thread import (ACCEPTED, AGENT, COMMENT, ISSUE, NOTE_PATH, OTHER, PROJECT,
                               REPLY, ROOT, ROOT_PATH, USER, WS, fixture, row, writes)
from test_native_operations import AUTH, project_row

JOB = "t5-isolated-job"
APPROVAL = "t5-isolated-approval"
DOT = "fixture-dot"
SCOPE = "核对样本 v3，限一次"
REFERENCE = f"https://fixture.invalid/fixture/issues/{ISSUE}#comment-{REPLY}"


def digest(value):
    wire = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return sha256(wire.encode()).hexdigest()


@asynccontextmanager
async def isolated(state):
    """Reopen all stores in the CLI process. Only the parent owns the HTTP origin."""
    directory = state.parent
    config = json.loads((directory / "fixture.json").read_text())
    mailbox = Store(directory / "mailbox.db")
    instance = Instance(
        f"http://127.0.0.1:{config['port']}", USER, AUTH, True, frozenset({DOT}),
        {WS: Workspace(AGENT, None, None, audit_thread_projects=frozenset({PROJECT}))},
        frozenset({"reply_issue_thread"}),
    )
    gateway = Gateway({"fixture": instance}, directory / "gateway")
    fault = os.environ["T5_TEST_FAULT"]
    trace = directory / f"{os.getpid()}.jsonl"

    def record(name, arguments, response=None):
        with trace.open("a") as output:
            print(json.dumps([name, arguments, response]), file=output)

    async def call_mailbox(name, arguments):
        if name == "whoami" and arguments == {}:
            return {"service": "task-mailbox", "subject": DOT, "execution_enabled": False}
        if name not in {"list_events", "get_job", "get_result", "publish_result"}:
            raise AssertionError(name)
        if name == "publish_result":
            record("publish_attempt", arguments)
            if fault == "before_publish":
                os.kill(os.getpid(), signal.SIGKILL)
            if fault == "blocked":
                raise TimeoutError("mailbox unavailable")
        response = getattr(mailbox, name)(**arguments)
        record(name, arguments, response)
        if name == "publish_result" and fault == "lost_ack":
            os.kill(os.getpid(), signal.SIGKILL)
        return response

    async def decision(name, arguments):
        if name == "get_approval_connection" and arguments == {"project_id": PROJECT}:
            return dict(connection_type="confidential_oauth", caller_scope="fixture-g8",
                        project_id=PROJECT, permissions=["approval_attest"])
        if name != "get_approval_request" or arguments != {"project_id": PROJECT, "request_id": APPROVAL}:
            raise AssertionError((name, arguments))
        record(name, arguments, config["approval"])
        return config["approval"]

    async def multica(name, arguments):
        if name not in {"read_issue_thread", "reply_issue_thread", "list_projects"}:
            raise AssertionError(name)
        if name == "reply_issue_thread":
            # Read through a separate connection to prove the intent was committed before dispatch.
            with closing(sqlite3.connect(state)) as db:
                intent, = db.execute("SELECT intent FROM t5_jobs WHERE job_id=?", (JOB,)).fetchone()
            record("frozen", json.loads(intent), mailbox.get_job(JOB)["latest_result_version"])
        if name == "reply_issue_thread" and fault == "overlap":
            # Both CLI processes have an intent and see version zero before either can POST.
            (directory / f"{os.getpid()}.ready").touch()
            deadline = time.monotonic() + 8
            while len(list(directory.glob("*.ready"))) < 2:
                if time.monotonic() > deadline:
                    raise TimeoutError("second poll did not reach the gateway")
                time.sleep(0.01)
        if name == "reply_issue_thread" and fault == "hold":
            (directory / "holding").touch()
            if sys.stdin.readline() != "resume\n":
                raise AssertionError("missing release")
        response = gateway.call(DOT, name, arguments)
        record(name, arguments, response)
        return response

    async def resolve(job):
        grant = config["grant"]
        if (job["job_id"], job["payload_hash"]) == (grant["job_id"], grant["payload_hash"]):
            return grant

    yield dict(recipient=DOT, principal=DOT, member_id=USER, mailbox=call_mailbox,
               decision=decision, multica=multica, resolve=resolve)


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.directory / "mailbox.db")
        self.payload = dict(schema_version=1, origin_task_id=ISSUE, sender="fixture-owner",
                            recipient=DOT, report_route="original-job", target={"issue": ISSUE},
                            content="请核对原卡样本")
        self.job = self.store.submit_job(JOB, self.payload, digest(self.payload))
        self.comments = [row(ROOT, None), row(REPLY, ROOT)]
        self.disconnect = False
        self.keys = []

        def save(body):
            comment = row(COMMENT, body["parent_id"], content=body["content"])
            self.comments.append(comment)
            return None if self.disconnect else comment

        adapter, self.calls, self.routes = self.enterContext(fixture({
            ("GET", ROOT_PATH): self.comments, ("POST", NOTE_PATH): save,
            ("GET", "/api/projects?limit=100&offset=0"): {
                "projects": [project_row(lead_type="agent", lead_id=AGENT)], "total": 1, "has_more": False,
            },
        }, idempotency_keys=self.keys))
        binding = dict(project_id=PROJECT, request_id=APPROVAL, issue_ref=REFERENCE,
                       scope=SCOPE, approver_id=OTHER, attested_by="fixture-g8")
        self.approval = dict(binding, decision="approved", status="approved",
                             reply_ref="dot:isolated:dm-7:message-23")
        self.grant = dict(binding, job_id=JOB, payload_hash=self.job["payload_hash"],
                          action="核对样本", version="v3", instance_id="fixture", workspace_id=WS,
                          issue_id=ISSUE, thread_id=ROOT, parent_id=REPLY, target_type="agent",
                          target_id=AGENT, active=True, endpoint="accepted")
        self.port = adapter()._http._port
        self.traces = []

    def start(self, fault="", *, stop_new=False, state="dot.db"):
        config = dict(port=self.port, grant=self.grant, approval=self.approval)
        path = self.directory / "fixture.json"
        if not path.exists() or json.loads(path.read_text()) != config:
            path.write_text(json.dumps(config))
        command = [sys.executable, "-B", "-m", "t5_handoff", "--state", str(self.directory / state),
                   "--factory", "test_t5_handoff_recovery:isolated"]
        if stop_new:
            command.append("--stop-new")
        env = dict(PYTHONPATH=os.pathsep.join(map(str, IMPORTS)), T5_TEST_FAULT=fault)
        process = subprocess.Popen(command, cwd=REPO, env=env, text=True, stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.reap, process)
        return process

    @staticmethod
    def reap(process):
        if process.poll() is None:
            process.kill()
            process.communicate()

    def finish(self, process, expected=(0,), *, release=None):
        out, err = process.communicate(input=release, timeout=20)
        self.assertIn(process.returncode, expected, (out, err))
        trace = (self.directory / f"{process.pid}.jsonl").read_text().splitlines()
        self.traces.append([json.loads(line) for line in trace])
        return out

    def poll(self, fault="", *, pending=None, **options):
        killed = fault in {"before_publish", "lost_ack"}
        expected = -signal.SIGKILL if killed else int(pending is not None)
        output = self.finish(self.start(fault, **options), (expected,))
        if killed:
            return
        report = json.loads(output)
        self.assertIsNone(report["scan_error"])
        if pending is not None:
            self.assertEqual(report["jobs"], [
                dict(job_id=JOB, phase="pending", reason=pending, next_owner=DOT)
            ])
        return report["jobs"]

    def calls_for(self, name, *, last=False):
        traces = self.traces[-1:] if last else self.traces
        return [(args, result) for trace in traces for tool, args, result in trace if tool == name]

    def assert_single_delivery(self):
        self.assertEqual([(method, path) for method, path, *_ in writes(self.calls)], [("POST", NOTE_PATH)])
        self.assertEqual([item["id"] for item in self.comments], [ROOT, REPLY, COMMENT])
        comment = self.comments[-1]
        self.assertEqual((comment["parent_id"], comment["author_id"]), (REPLY, USER))
        self.assertIn(f"mention://agent/{AGENT}", comment["content"])
        sends = self.calls_for("reply_issue_thread")
        args = sends[0][0]
        self.assertTrue(all(request == args for request, _ in sends))
        handoff = str(UUID(args["request_id"]))
        self.assertIn(f"audit-handoff:{handoff}:{self.keys[0]}", comment["content"])
        self.assertIn(APPROVAL, comment["content"])
        self.assertIn(SCOPE, comment["content"])
        return handoff

    def assert_result(self, handoff, phase="delivered"):
        self.assertEqual(self.store.stats()["jobs"], 1)
        self.assertEqual(self.store.stats()["results"], 1)
        self.assertEqual(self.store.get_job(JOB)["latest_result_version"], 1)
        receipt = self.store.get_result(JOB, 1)
        result = receipt["result"]
        self.assertEqual(receipt["job_id"], JOB)
        self.assertEqual(receipt["result_hash"], digest(result))
        self.assertEqual((result["approval_ref"], result["handoff_id"], result["comment_id"], result["phase"]),
                         (APPROVAL, handoff, COMMENT, phase))
        if phase == "delivered":
            self.assertEqual((receipt["status"], result["next_owner"], result["decision"]),
                             ("UNKNOWN", AGENT, "approved"))
        self.assertIn(({"job_id": JOB, "version": 1}, receipt), self.calls_for("get_result"))
        event = self.store.list_events()["events"][-1]
        self.assertEqual((event["event_id"], event["job_id"], event["data"]["result_hash"]),
                         (receipt["event_id"], JOB, receipt["result_hash"]))
        return receipt

    def test_sigkill_before_publish_recovers_from_empty_increment(self):
        self.assertEqual(writes(self.calls), [])
        self.poll("before_publish")
        handoff = self.assert_single_delivery()
        frozen, version = self.calls_for("frozen")[-1]
        self.assertEqual(version, 0)
        self.assertEqual(frozen["principal"], DOT)
        self.assertEqual(frozen["approval"], self.approval)
        self.assertEqual(frozen["grant"], self.grant)
        self.assertEqual(frozen["args"], self.calls_for("reply_issue_thread")[0][0])
        self.assertEqual(self.store.stats()["results"], 0)
        self.assertEqual(self.store.get_job(JOB)["latest_result_version"], 0)
        cursor = self.store.list_events()["next_cursor"]
        self.assertGreater(cursor, 0)
        recovered, = self.poll()
        self.assertEqual([(args["cursor"], page["events"]) for args, page in self.calls_for("list_events", last=True)],
                         [(cursor, [])])
        self.assertTrue(self.calls_for("get_job", last=True))
        self.assertTrue(self.calls_for("read_issue_thread", last=True))
        self.assertEqual(self.assert_single_delivery(), handoff)
        receipt = self.assert_result(handoff)
        self.assertEqual(recovered, dict(job_id=JOB, **receipt["result"], event_id=receipt["event_id"],
                                         version=1, result_hash=receipt["result_hash"]))
        attempts = self.calls_for("publish_attempt")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(attempts[0], attempts[1])
        self.poll()
        self.assertEqual(self.assert_single_delivery(), handoff)
        self.assertEqual(self.assert_result(handoff), receipt)
        self.assertEqual(len(self.calls_for("get_approval_request")), 1)
        print(json.dumps(dict(J=JOB, A=APPROVAL, H=handoff, C=COMMENT, E=receipt["event_id"],
                              cursor=cursor, version=receipt["version"], sha256=receipt["result_hash"],
                              next_owner=receipt["result"]["next_owner"], posts=len(writes(self.calls)),
                              recovery_posts=len(writes(self.calls)) - 1, results=self.store.stats()["results"])))

    def test_sigkill_after_mailbox_commit_preserves_event_and_exact_version(self):
        self.poll("lost_ack")
        handoff = self.assert_single_delivery()
        committed = self.store.get_result(JOB, 1)
        self.poll()
        self.assertEqual(self.assert_result(handoff), committed)
        # Even a blind retry of the exact wire request must return the same immutable version.
        self.assertEqual(self.store.publish_result(**self.calls_for("publish_attempt")[0][0]), committed)
        self.assertEqual(self.store.stats()["results"], 1)
        for attempt, _ in self.calls_for("publish_attempt"):
            self.assertEqual(attempt, {key: committed[key] for key in ("job_id", "event_id", "status", "result")})
        self.assertEqual(self.assert_single_delivery(), handoff)

    def test_same_cli_state_rejects_overlap_before_first_tool_call(self):
        first = self.start("hold")
        deadline = time.monotonic() + 8
        while not (self.directory / "holding").exists():
            if first.poll() is not None or time.monotonic() > deadline:
                self.fail("first worker did not reach the send boundary")
            time.sleep(0.01)
        second = self.start()
        out, err = second.communicate(timeout=10)
        self.assertEqual((second.returncode, out), (1, ""))
        self.assertEqual(json.loads(err), {"status": "interrupted", "reason": "BlockingIOError"})
        self.assertFalse((self.directory / f"{second.pid}.jsonl").exists())
        self.assertFalse(writes(self.calls))
        self.finish(first, release="resume\n")
        self.assert_result(self.assert_single_delivery())

    def test_simultaneous_polls_share_one_intent_and_one_event(self):
        # Two independent hosts have separate CLI locks but share the same gateway and mailbox.
        workers = [self.start("overlap", state=f"dot-{i}.db") for i in range(2)]
        for process in workers:
            out = self.finish(process, expected=(0, 1))
            report = json.loads(out)
            self.assertIsNone(report["scan_error"])
            job, = report["jobs"]
            if process.returncode == 1:
                self.assertEqual((job["phase"], job["reason"]), ("pending", "delivery_unconfirmed"))
            else:
                self.assertEqual(job["phase"], "delivered")
        self.assertEqual(self.store.stats()["results"], 1)
        self.poll(state="dot-0.db")
        self.poll(state="dot-1.db")
        ready = [next((args, version) for name, args, version in trace if name == "frozen")
                 for trace in self.traces[:2]]
        self.assertEqual([version for _, version in ready], [0, 0])
        self.assertEqual(ready[0][0], ready[1][0])
        self.assert_result(self.assert_single_delivery())

    def test_gateway_disconnect_reopens_claim_and_finds_original_comment(self):
        self.disconnect = True
        self.poll(pending="delivery_unconfirmed")
        self.assertEqual(self.calls_for("reply_issue_thread")[0][1]["status"], "unknown")
        self.assertEqual(self.store.stats()["results"], 0)
        self.poll()
        self.assert_result(self.assert_single_delivery())
        self.assertEqual(self.keys, [self.keys[0], self.keys[0]])
        self.assertEqual([reply["status"] for _, reply in self.calls_for("reply_issue_thread")],
                         ["unknown", "confirmed"])

    def test_duplicate_and_conflicting_submissions_do_not_replace_original(self):
        self.assertEqual(self.store.submit_job(JOB, self.payload, digest(self.payload)), self.job)
        changed = dict(self.payload, content="另一请求")
        with self.assertRaisesRegex(ValueError, "different payload"):
            self.store.submit_job(JOB, changed, digest(changed))
        self.assertEqual(self.store.get_job(JOB), self.job)
        self.poll()
        self.poll()
        self.assert_result(self.assert_single_delivery())

    def test_same_event_with_different_body_is_held_for_reconciliation(self):
        self.poll("before_publish")
        attempt = self.calls_for("publish_attempt")[0][0]
        conflict = dict(attempt, result=dict(attempt["result"], next_owner=OTHER))
        original = self.store.publish_result(**conflict)
        self.poll(pending="ResultConflict")
        self.assertIn(({"job_id": JOB, "version": 1}, original), self.calls_for("get_result", last=True))
        self.assertFalse(self.calls_for("publish_attempt", last=True))
        self.assertEqual(self.store.stats()["results"], 1)
        self.assertEqual(self.store.get_result(JOB), original)
        self.assert_single_delivery()

    def test_pending_then_wrong_scope_never_posts(self):
        self.approval["status"] = "pending"
        self.approval.pop("decision")
        self.poll(pending="approval_pending")
        self.approval.update(status="approved", decision="approved", scope="另一个动作 v4")
        self.poll(pending="approval_scope_changed")
        self.assertEqual(len(self.calls_for("get_approval_request")), 2)
        self.assertEqual(writes(self.calls), [])
        self.assertEqual(self.store.stats()["results"], 0)

    def test_missing_and_ambiguous_delivery_after_disconnect_never_resends(self):
        self.disconnect = True
        self.poll(pending="delivery_unconfirmed")
        saved = self.comments.pop()
        self.poll(pending="delivery_unconfirmed")
        self.comments.extend([saved, dict(saved, id=OTHER)])
        self.poll(pending="delivery_unconfirmed")
        self.assertEqual(len(writes(self.calls)), 1)
        self.assertEqual(self.store.stats()["results"], 0)
        self.comments.pop()
        self.poll(stop_new=True)
        self.assert_result(self.assert_single_delivery())

    def test_declined_only_reports_disposition(self):
        self.approval.update(status="declined", decision="declined")
        self.poll()
        self.poll()
        receipt = self.assert_result(self.assert_single_delivery(), "declined")
        self.assertEqual(receipt["result"]["decision"], "declined")
        self.assertIn("拒绝", self.comments[-1]["content"])
        self.assertNotIn("audit-handoff-accepted", self.comments[-1]["content"])

    def test_stop_new_still_reports_existing_delivery_after_mailbox_outage(self):
        self.poll("blocked", pending="TimeoutError")
        handoff = self.assert_single_delivery()
        self.assertTrue(self.calls_for("publish_attempt"))
        self.assertEqual(self.store.stats()["results"], 0)
        self.poll(stop_new=True)
        self.assert_result(handoff)
        self.assertEqual(self.assert_single_delivery(), handoff)

    def test_incomplete_or_altered_original_blocks_report_without_new_post(self):
        self.poll("before_publish")
        saved = self.comments[-1]
        self.routes["GET", ROOT_PATH] = (200, self.comments, {"X-Comments-Truncated": "true"})
        self.poll(pending="incomplete_thread")
        self.assertEqual(self.store.stats()["results"], 0)
        self.routes["GET", ROOT_PATH] = self.comments
        for change in (dict(author_id=OTHER), dict(parent_id=ROOT), dict(deleted_at=saved["created_at"]),
                       dict(content=saved["content"].replace(f"agent/{AGENT}", f"agent/{OTHER}"))):
            with self.subTest(change=change):
                self.comments[-1] = {**saved, **change}
                reason = "delivery_unconfirmed" if "deleted_at" in change else "delivery_evidence_unconfirmed"
                self.poll(pending=reason)
                self.assertTrue(self.calls_for("read_issue_thread", last=True))
                self.assertEqual(self.store.stats()["results"], 0)
                self.assertEqual(len(writes(self.calls)), 1)
        self.comments[-1] = saved
        self.poll()
        self.assert_result(self.assert_single_delivery())

    def test_signed_acceptance_survives_late_delivery_replay(self):
        from t5_handoff.result import read_progress

        self.poll("before_publish")
        handoff = self.assert_single_delivery()
        late = self.calls_for("publish_attempt")[0][0]
        acceptance = dict(handoff_id=handoff, action=self.grant["action"], version=self.grant["version"],
                          next_step="核对样本清单")
        self.comments.append(row(ACCEPTED, COMMENT, author_type="agent", author_id=AGENT,
                                 content="audit-handoff-accepted " + json.dumps(acceptance)))
        self.poll()
        signed = self.store.get_result(JOB)
        self.assertEqual(signed["result"]["phase"], "accepted")
        self.assertEqual(signed["result"]["accepted_comment_id"], ACCEPTED)
        self.assertEqual(signed["result"]["comment_id"], COMMENT)
        self.assertEqual(signed["version"], 1)
        self.assertEqual(signed["result"]["next_step"], acceptance["next_step"])
        self.assertEqual(self.store.publish_result(**late)["version"], 2)
        self.assertEqual(self.poll(), [])
        with closing(sqlite3.connect(self.directory / "dot.db")) as db:
            progress, done = db.execute("SELECT progress,done FROM t5_jobs WHERE job_id=?", (JOB,)).fetchone()
        self.assertEqual(done, 1)

        async def read(name, arguments):
            self.assertIn(name, {"get_job", "get_result"})
            return getattr(self.store, name)(**arguments)

        self.assertEqual(asyncio.run(read_progress(read, json.loads(progress))), signed)
        self.assertEqual(len(writes(self.calls)), 1)
        self.assertEqual(self.store.get_result(JOB, signed["version"]), signed)


if __name__ == "__main__":
    unittest.main()
