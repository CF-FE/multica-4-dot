from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import urlencode
from unittest.mock import patch
from uuid import UUID

from multica_backend.gateway import Gateway, Instance, Workspace
from multica_backend.native_http import NativeHTTPError
from multica_backend.native_operations import NativeOperationError

from test_native_operations import ISSUE_PATH, issue_row, AGENT, COMMENT, ISSUE, NOTE_PATH, OTHER, PROJECT, REQUEST, USER, WS, fixture, scoped, writes


ROOT, REPLY, ACCEPTED = (str(UUID(int=i)) for i in range(101, 104))
NOW = "2026-12-01T10:00:00Z"
CURSOR = "2026-12-01T10:00:00.907276Z"
ROOT_PATH = NOTE_PATH + "?" + urlencode({"thread": ROOT, "tail": 50})
LOOKUP_PATH = NOTE_PATH + "/idempotent?" + urlencode({"parent_id": ROOT, "type": "comment"})
READ = {"workspace_id": WS, "project_id": PROJECT, "issue_id": ISSUE, "thread_id": ROOT}
WRITE = scoped(thread_id=ROOT, parent_id=ROOT, target_type="agent", target_id=AGENT, content="Review v3")


def row(id, parent_id, *, author_type="member", author_id=USER, content="original"):
    return {"id": id, "issue_id": ISSUE, "parent_id": parent_id, "author_type": author_type,
            "author_id": author_id, "content": content, "type": "comment", "revision": 1,
            "created_at": NOW, "updated_at": NOW, "unused": "not projected"}


class AuditThreadTests(unittest.TestCase):
    def test_only_reads_recover_a_cross_page_missing_parent_from_same_thread(self):
        root, parent, child, old = row(ROOT,None), row(REPLY,ROOT), row(ACCEPTED,REPLY), row(OTHER,ROOT)
        headers = {"X-Multica-Next-Before": CURSOR, "X-Multica-Next-Before-Id": ACCEPTED}
        older = ROOT_PATH + "&" + urlencode({"before": CURSOR, "before_id": ACCEPTED})
        full = NOTE_PATH + "?" + urlencode({"thread": ROOT})
        pages = {("GET", ROOT_PATH): (200,[root,child],headers), ("GET",older): [root,old]}
        with fixture({**pages, ("GET",full): [root,old,parent,child]}) as (adapter,calls,_):
            result = adapter().call("dot","read_issue_thread",READ)
            self.assertEqual(len(result["comments"]),4)
            with self.assertRaises(NativeOperationError):
                adapter().call("dot","reply_issue_thread",WRITE)
            self.assertFalse(writes(calls))
        for bad in ([root,old,child], [root,old,parent,dict(child, revision=2)],
                    [root,old,parent,parent,child], [root,old,dict(parent,parent_id=ACCEPTED),child]):
            with fixture({**pages, ("GET",full): bad}) as (adapter,calls,_):
                with self.assertRaises(NativeOperationError):
                    adapter().call("dot","read_issue_thread",READ)
                self.assertFalse(writes(calls))

    def test_reads_complete_pages_and_keeps_the_acknowledgement_actor_and_parent(self):
        root, reply = row(ROOT, None), row(REPLY, ROOT)
        ack = row(ACCEPTED, REPLY, author_type="agent", author_id=AGENT, content="accepted")
        headers = {"X-Multica-Next-Before": CURSOR, "X-Multica-Next-Before-Id": ACCEPTED}
        older = ROOT_PATH + "&" + urlencode({"before": CURSOR, "before_id": ACCEPTED})
        with fixture({("GET", ROOT_PATH): (200, [root, ack], headers),
                      ("GET", older): [root, reply]}) as (adapter, calls, _):
            result = adapter().call("dot", "read_issue_thread", READ)
            self.assertTrue(result["complete"])
            self.assertEqual([r["id"] for r in result["comments"]], [ROOT, REPLY, ACCEPTED])
            actual = result["comments"][2]
            self.assertEqual((actual["author_id"], actual["parent_id"]), (AGENT, REPLY))
            self.assertNotIn("unused", actual)
            self.assertFalse(writes(calls))

    def test_incomplete_or_broken_thread_neither_returns_a_complete_page_nor_posts(self):
        root = row(ROOT, None)
        cases = [
            ((200, [root], {"X-Comments-Truncated": "true"}), NativeHTTPError),
            ((200, [root], {"X-Multica-Next-Before": NOW}), NativeOperationError),
            ((200, [root, row(REPLY, ROOT), row(ACCEPTED, ROOT)],
              {"X-Multica-Next-Before": NOW, "X-Multica-Next-Before-Id": ACCEPTED}), NativeOperationError),
            ([root, row(REPLY, OTHER)], NativeOperationError),
            ([root, {**row(REPLY, ROOT), "issue_id": OTHER}], NativeOperationError),
            ([root, {**row(REPLY, ROOT), "folded_count": 1}], NativeOperationError),
        ]
        for page, error in cases:
            with self.subTest(page=page), fixture({("GET", ROOT_PATH): page}) as (adapter, calls, _):
                with self.assertRaises(error):
                    adapter().call("dot", "reply_issue_thread", WRITE)
                self.assertFalse(writes(calls))

    def test_lost_post_response_recovers_saved_comment_after_restart_without_resending(self):
        original = [row(ROOT, None)]
        saved = {}
        keys = []

        def commit_then_disconnect(body):
            self.assertEqual(body["parent_id"], ROOT)
            self.assertIn(f"mention://agent/{AGENT}", body["content"])
            self.assertIn(f"audit-handoff:{REQUEST}:", body["content"])
            saved.update(row(COMMENT, ROOT, content=body["content"]))
            original.append(saved)
            return None

        routes = {("GET", ROOT_PATH): original, ("POST", NOTE_PATH): commit_then_disconnect,
                  ("GET", LOOKUP_PATH): lambda _: saved}
        with fixture(routes, idempotency_keys=keys) as (adapter, calls, _):
            self.assertEqual(adapter().call("dot", "reply_issue_thread", WRITE)["status"], "unknown")
            restored = adapter().call("dot", "reply_issue_thread", WRITE)
            self.assertEqual(restored["status"], "confirmed")
            receipt = restored["receipt"]
            self.assertEqual((receipt["comment_id"], receipt["author_id"]), (COMMENT, USER))
            self.assertNotIn("trigger_status", receipt)
            original.remove(saved)
            self.assertEqual(adapter().call("dot", "reply_issue_thread", WRITE), restored)
            with self.assertRaisesRegex(NativeOperationError, "request_conflict"):
                adapter().call("dot", "reply_issue_thread", {**WRITE, "content": "different"})
            self.assertEqual(len(writes(calls)), 1)
            self.assertEqual(len(keys), 2)
            self.assertEqual(keys[0], keys[1])

    def test_rejects_nul_before_native_comment_normalization(self):
        with fixture({("GET", ROOT_PATH): [row(ROOT, None)]}) as (adapter, calls, _):
            with self.assertRaisesRegex(NativeOperationError, "invalid_arguments"):
                adapter().call("dot", "reply_issue_thread", {
                    **WRITE, "content": f"[@other](men\0tion://agent/{OTHER})",
                })
            self.assertNotIn(("GET", ROOT_PATH), [(method, path) for method, path, *_ in calls])
            self.assertFalse(writes(calls))

    def test_unknown_without_an_exact_match_never_resends_after_native_key_expiry(self):
        original = [row(ROOT, None)]

        def rejected_connection(body):
            original.append(row(COMMENT, ROOT, author_type="agent", author_id=AGENT, content=body["content"]))
            return None

        with fixture({("GET", ROOT_PATH): original, ("POST", NOTE_PATH): rejected_connection}) as (adapter, calls, _):
            first = adapter().call("dot", "reply_issue_thread", WRITE)
            replay = adapter().call("dot", "reply_issue_thread", WRITE)
            self.assertEqual(first["status"], "unknown")
            self.assertEqual(replay, {"instance_id": "fixture", "action": "reply_issue_thread",
                                     **scoped(), "status": "unknown", "reason": "reply_unconfirmed"})
            self.assertEqual(len(writes(calls)), 1)

    def test_native_thread_read_is_independent_of_reply_enrollment(self):
        with TemporaryDirectory() as directory:
            def gateway(projects):
                return Gateway({"fixture": Instance("http://127.0.0.1:1", USER, "unused", True,
                    frozenset({"dot"}), {WS: Workspace(AGENT, None, None, audit_thread_projects=projects)},
                    frozenset())}, Path(directory))

            gw = gateway(frozenset())
            args = {"instance_id": "fixture", **READ}
            denied = {"error": {"code": "scope_unavailable"}}
            with fixture({("GET", ROOT_PATH): [row(ROOT, None)]}) as (adapter, calls, routes), \
                    patch.object(gw, "_operations", return_value=adapter()):
                self.assertEqual(gw.call("other", "read_issue_thread", args), denied)
                self.assertEqual(gw.call("dot", "read_issue_thread", dict(args, workspace_id=OTHER)), denied)
                self.assertEqual(gw.call("dot", "reply_issue_thread", {"instance_id": "fixture", **WRITE}), denied)
                self.assertFalse(calls)
                result = gw.call("dot", "read_issue_thread", args)
                self.assertTrue(result["complete"])
                self.assertEqual(result["comments"][0]["id"], ROOT)
                calls.clear()
                routes["GET", ISSUE_PATH] = issue_row(project_id=OTHER)
                self.assertEqual(gw.call("dot", "read_issue_thread", args), {"error": {"code": "scope_mismatch"}})
                self.assertNotIn(ROOT_PATH, [path for _, path, *_ in calls])
                self.assertFalse(writes(calls))
            self.assertEqual(gateway(frozenset({PROJECT})).call(
                "dot", "reply_issue_thread", {"instance_id": "fixture", **WRITE}),
                {"error": {"code": "write_capability_disabled"}})


class MailboxReturnTests(unittest.TestCase):
    def test_verified_receipt_only_and_recovery(self):
        from test_native_operations import project_row, PROJECT_PATH, run_row
        from multica_backend.mailbox import _canonical_digest
        marker = "mailbox-review/1 review-" + ROOT + " v1"
        args = {**WRITE, "content": marker + "\nreport"}
        original = row(ROOT, None, author_type="agent", author_id=OTHER, content="G8-REVIEW/1\ncheck")
        project = project_row(lead_type="agent", lead_id=AGENT)
        saved, comments = {}, [original]

        def lost(body):
            saved.update(row(COMMENT, ROOT, content=body["content"]))
            comments.append(saved)
            return None

        routes = {("GET", ROOT_PATH): comments, ("GET", PROJECT_PATH): project,
                  ("POST", NOTE_PATH): lost, ("GET", LOOKUP_PATH): lambda _: saved}
        with fixture(routes) as (adapter, calls, _), patch(
                "multica_backend.mailbox.Mailbox.from_env") as get, patch(
                "multica_backend.wakeup_write.timeline", return_value=[]) as timeline:
            box = get.return_value
            box._session.return_value.tool.return_value = {"job_id": "review-" + ROOT, "project_receipt_sha256": _canonical_digest(dict(args, instance_id="fixture"))}
            def send(a=args):
                return adapter().call("dot", "reply_issue_thread", a)
            for bad in (dict(content=marker), dict(content=marker+" v2"), dict(request_id=OTHER)):
                with self.assertRaisesRegex(NativeOperationError, "mailbox_return_unconfirmed"):
                    send(dict(args, **bad))
            with patch.dict(original, revision=2), self.assertRaises(NativeOperationError):
                send()
            with patch.dict(project, lead_id=OTHER), self.assertRaisesRegex(NativeOperationError, "lead_or_scope"):
                send()
            comments.append(row(ACCEPTED, ROOT, content=marker))
            with self.assertRaisesRegex(NativeOperationError, "already_covered"):
                send()
            comments.pop()
            timeline.return_value = [run_row()]
            with self.assertRaisesRegex(NativeOperationError, "issue_run_in_flight"):
                send()
            timeline.return_value = []
            self.assertFalse(writes(calls))
            self.assertEqual(send()["status"], "unknown")
            self.assertEqual(send()["status"], "confirmed")
            self.assertEqual(send()["status"], "confirmed")
            self.assertEqual(len(writes(calls)), 1)
