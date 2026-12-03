"""Check gateway POSTs and native replies without asserting Run or business effects."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock
import unittest
from uuid import UUID

from multica_backend.gateway import Gateway, Instance, Workspace

from test_audit_thread import LOOKUP_PATH, ROOT, ROOT_PATH, WRITE, row
from test_native_operations import AGENT, AUTH, NOTE_PATH, OTHER, PROJECT, REVIEWER, USER, WS, fixture, writes


ALTERNATE_REQUEST = str(UUID(int=201))
NEXT_ROUND_REQUEST = str(UUID(int=202))
NEXT_ROUND_PARENT = str(UUID(int=203))
ACTION = "reply_issue_thread"
INPUT = {"instance_id": "fixture", **WRITE}


@contextmanager
def replies(*, concurrent=False, lose_post_response=False):
    gate = Barrier(2, timeout=5) if concurrent else None
    lock = Lock()
    comments = [row(ROOT, None), row(NEXT_ROUND_PARENT, ROOT, content="Second verified work item")]
    saved = []
    root_reads = 0

    def read_thread(_):
        nonlocal root_reads
        with lock:
            root_reads += 1
            count = root_reads
            snapshot = list(comments)
        # Both discoverers must see the original state before either sends.
        if gate is not None and count <= 2:
            gate.wait()
        return snapshot

    def native_write(body):
        with lock:
            comment = row(str(UUID(int=400 + len(saved))), body["parent_id"], content=body["content"])
            saved.append(comment)
            comments.append(comment)
        if lose_post_response:
            return None
        return comment

    routes = {("GET", ROOT_PATH): read_thread, ("POST", NOTE_PATH): native_write}
    # A recovery can still read the thread if the native idempotency index no
    # longer retains the key. The exact native comment is the recovery anchor.
    routes["GET", LOOKUP_PATH] = (404, {"error": "fixture: key absent"})
    with fixture(routes) as (adapter, calls, _), TemporaryDirectory() as directory:
        origin = f"http://127.0.0.1:{adapter()._http._port}"
        instances = {"fixture": Instance(origin, USER, AUTH, True, frozenset({"original-router", "observer"}),
                                        {WS: Workspace(AGENT, None, None, audit_thread_projects=frozenset({PROJECT}))},
                                        frozenset({ACTION}))}

        def gateway():
            return Gateway(instances, Path(directory))

        yield gateway, calls, saved


def discover(gateway, first, second):
    clients = [gateway(), gateway()]
    with ThreadPoolExecutor(max_workers=2) as workers:
        both = [workers.submit(client.call, principal, ACTION, args)
                for client, (principal, args) in zip(clients, (first, second))]
        return [request.result(timeout=10) for request in both]


class OutcomeFollowupConcurrencyTests(unittest.TestCase):
    def test_independent_discoverers_use_one_original_router_and_stable_operation(self):
        for lose_response in (False, True):
            with self.subTest(lose_response=lose_response):
                with replies(concurrent=True, lose_post_response=lose_response) as (gateway, calls, saved):
                    request = ("original-router", INPUT)
                    results = discover(gateway, request, request)
                    self.assertTrue(all(entry["status"] in {"confirmed", "unknown"} for entry in results))
                    replay = gateway().call("original-router", ACTION, INPUT)
                    self.assertEqual(replay["status"], "confirmed")
                    self.assertEqual(replay["receipt"]["comment_id"], saved[0]["id"])
                    self.assertEqual(len(writes(calls)), 1)
                    self.assertEqual(len(saved), 1)

    def test_fresh_ids_or_distinct_principals_do_not_coalesce_same_business_item(self):
        operations = [
            ("original-router", {**INPUT, "request_id": ALTERNATE_REQUEST}),
            ("observer", INPUT),
        ]
        for other in operations:
            with self.subTest(principal=other[0], request_id=other[1]["request_id"]):
                with replies(concurrent=True) as (gateway, calls, saved):
                    results = discover(gateway, ("original-router", INPUT), other)
                    self.assertEqual([entry["status"] for entry in results], ["confirmed", "confirmed"])
                    self.assertEqual(len(writes(calls)), 2)
                    self.assertEqual(len(saved), 2)
                    self.assertEqual(len({entry["receipt"]["comment_id"] for entry in results}), 2)

    def test_lost_response_reuses_original_request_and_recovers_exact_native_reply(self):
        with replies(lose_post_response=True) as (gateway, calls, saved):
            unknown = gateway().call("original-router", ACTION, INPUT)
            self.assertEqual(unknown["status"], "unknown")
            recovered = gateway().call("original-router", ACTION, INPUT)
            self.assertEqual(recovered["status"], "confirmed")
            self.assertEqual(recovered["receipt"]["comment_id"], saved[0]["id"])
            self.assertEqual(gateway().call("original-router", ACTION, INPUT), recovered)
            self.assertEqual(len(writes(calls)), 1)
            self.assertEqual(len(saved), 1)

    def test_valid_new_round_new_receipt_and_changed_content_or_scope_cannot_reuse_old_key(self):
        with replies() as (gateway, calls, saved):
            principal = "original-router"
            first = gateway().call(principal, ACTION, INPUT)
            self.assertEqual(first["status"], "confirmed")
            moved = {**INPUT, "parent_id": NEXT_ROUND_PARENT, "target_id": REVIEWER, "content": "Review v4"}
            for altered in ({**INPUT, "content": "Change the same round"},
                            {**INPUT, "parent_id": NEXT_ROUND_PARENT}, moved):
                self.assertEqual(gateway().call(principal, ACTION, altered), {"error": {"code": "request_conflict"}})
            self.assertEqual(gateway().call(principal, ACTION, {**moved, "project_id": OTHER}),
                             {"error": {"code": "scope_unavailable"}})
            self.assertEqual(len(writes(calls)), 1)
            second = gateway().call(principal, ACTION, {**moved, "request_id": NEXT_ROUND_REQUEST})
            self.assertEqual(second["status"], "confirmed")
            self.assertEqual(second["receipt"]["parent_id"], NEXT_ROUND_PARENT)
            self.assertEqual(second["receipt"]["target_id"], REVIEWER)
            self.assertNotEqual(first["receipt"]["comment_id"], second["receipt"]["comment_id"])
            self.assertEqual(len(writes(calls)), 2)
            self.assertEqual(len(saved), 2)
            self.assertEqual({entry["parent_id"] for entry in saved}, {ROOT, NEXT_ROUND_PARENT})
