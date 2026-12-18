"""No network: exercise the production owner, designer, return and next-version methods."""
import json
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from hashlib import sha256
from unittest.mock import Mock
from cover_cycle import Host
from cycle import Slots, canonical, next_version, SCENE
from test_assets import uid, image


class Handoff(unittest.TestCase):
    def setUp(self):
        guard = patch("cycle.guarded_claim", side_effect=lambda subject, effect: effect())
        self.guard = guard.start()
        self.addCleanup(guard.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        h = self.h = object.__new__(Host)
        h.root = Path(temp.name)
        (h.root / "cover").mkdir()
        h.policy = json.loads(Path(__file__).with_name("policy.json").read_bytes())
        h.policy.update(enabled=True, enabled_at="2026-01-01T00:00:00Z")
        (h.root / "cover/policy.json").write_text(canonical(h.policy))
        h.slots = Slots(h.root / "slots.sqlite3")
        h.db = sqlite3.connect(":memory:")
        self.addCleanup(h.db.close)
        h.db.executescript(
            """CREATE TABLE fanren_outcome_units(snapshot, id);
            CREATE TABLE outbox(site_id, receipt);
            CREATE TABLE fanren_outcome_outbox(id, operation, revision, receipt);"""
        )
        h.issue = uid(99)
        h.refresh = Mock()
        self.lead = h.policy["lead"]
        self.artist = h.policy["designer"]
        self.qa = h.policy["reviewers"][0]
        self.comments = {}
        self.blobs = {}
        h.read = self.blobs.__getitem__
        h.native = lambda *args: (
            [
                dict(
                    user_id=h.policy["approver"],
                    workspace_id=h.policy["workspace"],
                    role="owner",
                )
            ]
            if args[0] == "workspace"
            else dict(id=args[-1], workspace_id=h.policy["workspace"], status="idle")
        )
        h.thread = SimpleNamespace(
            comments=self.comments,
            in_scope=lambda row: True,
            reference=lambda x: x,
            receipt=self.receipt,
            matching=lambda kind, who: [],
        )
        h.agent = self.lead
        h.run = uid(40)
        h.parent = uid(9)
        h.post = lambda body, key: self.note(
            uid(500 + len(self.comments)), h.agent, body
        )
        self.brief = self.note(uid(70), self.lead, "original creative brief")
        self.asset, self.manifest = self.files(10)
        self.start(1, None)

    def note(self, cid, author, body):
        row = dict(
            id=cid,
            parent_id=self.h.parent,
            author_id=author,
            author_type="agent",
            source_task_id=self.h.run,
            revision=1,
            content=body,
            created_at="2026-02-01T04:00:00Z",
        )
        self.comments[cid] = row
        return row

    def receipt(self, cid, kind, author):
        row = self.comments[cid]
        self.assertEqual(row["author_id"], author)
        data = json.loads(row["content"])
        self.assertEqual(data["kind"], kind)
        return data, row["created_at"]

    def files(self, seed):
        row = self.note(uid(seed * 100), self.artist, "delivery")
        row["attachments"] = []
        manifest = {}
        for index, key in enumerate(["original", "titled", "masked"]):
            identifier = uid(seed * 100 + index + 1)
            size = 160 if index else 512
            self.blobs[identifier] = image(size, size, seed + index)
            row["attachments"].append(dict(id=identifier))
            manifest[key] = dict(
                id=identifier, sha256=sha256(self.blobs[identifier]).hexdigest()
            )
        return row["id"], manifest

    def start(self, n, previous):
        h = self.h
        h.source = uid(n)
        h.agent = self.lead
        h.run = uid(n + 10)
        h.parent = uid(9)
        version = "r1" if not previous else next_version(previous)
        h.site = h.thread.site = SimpleNamespace(
            task_id=h.issue,
            unit_id="11-10",
            sample_kind="natural",
            prior_registration_id=previous,
            target_version=version,
            scene=SCENE,
            observed_at="2026-02-01T00:00:00Z",
            workspace_id=h.policy["workspace"],
            project_id=h.policy["project"],
            owner_ref="agent:" + self.lead,
            origin=SimpleNamespace(instance_id="tencent", parent_comment_id=uid(9)),
            goal_scope="goal",
            success_criteria="quality",
            acceptance_node="internal",
            facts=dict(
                original_version=version,
                sample_version=version,
                sample_px=160,
                source_binding_verified=True,
                independent_review_verified=True,
                series_reference_verified=True,
                same_source_verified=True,
            ),
        )
        pid, eid, vid = uid(100 + n), uid(200 + n), uid(300 + n)
        h.prep = dict(producer_id=self.artist, reviewer_id=self.qa, comment_id=pid)
        self.note(
            pid,
            self.lead,
            canonical(
                dict(
                    h.prep,
                    kind="prepare",
                    execution_started=False,
                    artifact_version=version,
                )
            ),
        )
        refs = ["sha256:" + f["sha256"] for f in self.manifest.values()]
        self.note(
            eid,
            self.artist,
            canonical(
                dict(
                    kind="execution",
                    artifact_version=version,
                    cover_assets=self.manifest,
                    asset_comment_id=self.asset,
                    evidence_refs=refs,
                )
            ),
        )
        self.note(
            vid,
            self.qa,
            canonical(
                dict(
                    kind="verification",
                    artifact_version=version,
                    execution_comment_id=eid,
                    registration_id=h.source,
                    outcome="not_met",
                    registration_revision=6,
                    reason="title",
                    evidence_refs=refs,
                )
            ),
        )
        ref = dict(registration_id=h.source, revision=1, project_id=h.site.project_id)
        obs = dict(
            ref,
            verification_registration_id=h.source,
            verification_registration_revision=6,
            application_artifact_version=version,
            verification_artifact_version=version,
            outcome="not_met",
            execution=dict(event_id=eid, evidence_ref=eid),
            verification=dict(event_id=vid, evidence_ref=vid),
        )
        h.db.execute(
            "INSERT INTO fanren_outcome_outbox VALUES(?,'observe',1,?)",
            (h.source, canonical(dict(observation=obs))),
        )
        h.client = Mock()
        h.runtime = Mock()
        h.runtime.response.return_value = dict(
            observation=obs,
            current=True,
            status="not_met",
            reference=ref,
            target=dict(artifact_version=version),
        )

    def approve(self, method="layout"):
        h = self.h
        quote = h.propose(h.source_check(True), self.brief["id"], 3, method, "native")
        self.reply = self.note(uid(71), h.policy["approver"], "同意")
        self.reply.update(
            author_type="member",
            parent_id=quote["comment"],
            created_at="2026-02-01T04:03:00Z",
        )

    def test_three_turns_without_new_configuration_or_approval(self):
        h = self.h
        self.approve()
        for n in range(1, 4):
            result = h.attempt()
            self.assertEqual(result["round"], n)
            self.assertEqual(h.attempt()["dispatch"], result["dispatch"])
            h.agent = self.artist
            h.parent = result["dispatch"]
            h.run = uid(800 + n)
            self.assertEqual(h.claim()["status"], "granted")
            self.assertEqual(h.claim()["status"], "already_claimed")
            self.asset, self.manifest = self.files(10 + n)
            sent = h.finish(self.asset, self.manifest)
            self.assertEqual(h.finish(self.asset, self.manifest), sent)
            self.start(n + 1, h.source)
        with self.assertRaisesRegex(ValueError, "exhausted"):
            h.attempt()

    def test_reconcile_without_decision_service_or_write_lock(self):
        self.approve()
        h = self.h
        dispatch = h.attempt()["dispatch"]
        del h.client
        h._open_client = Mock(side_effect=PermissionError("no decision credential"))
        with h.slots.write():
            h.slots = Slots(h.slots.path)
            self.assertEqual(h.attempt()["dispatch"], dispatch)
            with closing(h.slots.reader()) as reader, self.assertRaises(sqlite3.OperationalError):
                reader.execute("DELETE FROM slots")
        h._open_client.assert_not_called()
        with self.assertRaises(PermissionError):
            h.source_check(True)
        h._open_client.assert_called_once()
        self.guard.assert_not_called()

    def test_read_only_continuation(self):
        self.approve()
        h = self.h
        dispatch = self.comments[h.attempt()["dispatch"]]
        dispatch["type"] = "comment"
        before = h.slots.get(h.source)
        q = self.note(uid(300), self.lead, "是否继续核对本次封面交接回执？")
        q.update(type="comment", parent_id=dispatch["id"], created_at="2026-02-01T04:04:00Z")
        a = self.note(uid(301), h.policy["approver"], "可以。")
        a.update(type="comment", parent_id=q["id"], author_type="member", created_at="2026-02-01T04:05:00Z")
        receipt = dict(kind="continuation", task=h.run, agent=self.lead, issue=h.issue,
                       workspace=h.policy["workspace"], project=h.policy["project"],
                       execution_authorized=False, question_id=q["id"], answer_id=a["id"],
                       question_revision=1, answer_revision=1, source="native", intent="yes",
                       question_sha=sha256(q["content"].encode()).hexdigest(),
                       answer_sha=sha256(a["content"].encode()).hexdigest())
        with patch("cover_cycle.continuation_reply", return_value=receipt) as call:
            self.assertEqual(h.inspect_continuation(a["id"])["status"], "receipt_checked")
            call.return_value = dict(receipt, intent="conditional", condition="verify_first")
            self.assertEqual(h.inspect_continuation(a["id"])["status"], "receipt_checked")
            call.return_value = dict(receipt, intent="conditional", condition="unknown")
            self.assertEqual(h.inspect_continuation(a["id"])["status"], "unconfirmed")
            call.return_value = dict(receipt, source="advisory")
            self.assertEqual(h.inspect_continuation(a["id"])["status"], "unconfirmed")
            call.return_value = dict(receipt, intent="pause")
            self.assertEqual(h.inspect_continuation(a["id"])["status"], "paused")
            for bad in (dict(project=uid(302)), dict(answer_sha="0"*64), dict(task=uid(303)),
                        dict(execution_authorized=True), dict(kind="approval")):
                call.return_value = dict(receipt, **bad)
                with self.assertRaises(ValueError):
                    h.inspect_continuation(a["id"])
            call.reset_mock()
            q["content"] = "是否开始返工？"
            with self.assertRaises(ValueError):
                h.inspect_continuation(a["id"])
            call.assert_not_called()
        self.assertEqual(h.slots.get(h.source), before)
        self.guard.assert_not_called()

    def test_lost_post_response_reconciled(self):
        self.approve()
        post = self.h.post

        def interrupt(body, key):
            post(body, key)
            raise TimeoutError

        self.h.post = interrupt
        with self.assertRaises(TimeoutError):
            self.h.attempt()
        self.assertEqual(self.h.attempt()["status"], "posted")

    def test_after_post_withdrawal_and_foreign_actor(self):
        self.approve()
        result = self.h.attempt()
        self.h.parent = result["dispatch"]
        with self.assertRaises(ValueError):
            self.h.claim()
        self.h.agent = self.artist
        self.reply["content"] = "撤回"
        with self.assertRaises(ValueError):
            self.h.claim()

    def test_never_repair_changed_or_pending_source(self):
        self.approve()
        self.h.runtime.response.return_value["current"] = False
        with self.assertRaises(ValueError):
            self.h.attempt()
        self.h.runtime.response.return_value["current"] = True
        self.h.site.facts["sample_version"] = "other"
        with self.assertRaises(ValueError):
            self.h.attempt()
        self.assertIsNone(self.h.slots.get(self.h.source))

    def test_intent_crash_resumes_only_before_send(self):
        self.approve()
        from unittest.mock import patch

        with patch.object(self.h.slots, "sending", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                self.h.attempt()
        self.h.run = uid(901)
        delivered = self.h.attempt()
        self.assertEqual(delivered["status"], "posted")
        self.assertEqual(
            self.comments[delivered["dispatch"]]["source_task_id"], uid(901)
        )

    def test_unknown_send_without_receipt_never_retries(self):
        self.approve()
        self.h.post = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            self.h.attempt()
        with self.assertRaisesRegex(ValueError, "unknown dispatch"):
            self.h.attempt()
        self.h.post.assert_called_once()

    def test_stop_new_still_allows_claimed_delivery(self):
        self.approve()
        h = self.h
        h.parent = h.attempt()["dispatch"]
        h.agent = self.artist
        h.run = uid(700)
        self.assertEqual(h.claim()["status"], "granted")
        h.policy["enabled"] = False
        asset, manifest = self.files(30)
        self.assertEqual(h.finish(asset, manifest)["status"], "delivered")
        with self.assertRaises(ValueError):
            h.eligible()

    def test_imagegen_dispatch_held_before_reservation(self):
        self.approve("imagegen")
        h = self.h
        with patch.object(h, "post") as post:
            self.assertEqual(h.attempt(), {"status":"blocked","reason":"cover_produce_writer_unavailable"})
            post.assert_not_called()
        self.assertIsNone(h.slots.get(h.source))

    def test_private_receipt_must_match_and_conflicting_native_stop_wins(self):
        h = self.h
        quote = h.propose(h.source_check(True), self.brief["id"], 1, "layout", "g8")
        original = h.runtime.response.return_value
        proof = dict(
            quote["request"],
            attested_by=h.policy["attestor"],
            approver_id=h.policy["approver"],
            status="approved",
            decision="approved",
            reply_ref="private",
            attested_at="2026-02-01T04:02:00Z",
        )
        h.runtime.response.side_effect = (
            lambda client, method, url: proof if "/approvals/" in url else original
        )
        proof["status"] = "pending"
        with self.assertRaises(ValueError):
            h.attempt()
        proof["status"] = "approved"
        h.parent = h.attempt()["dispatch"]
        h.agent = self.artist
        row = self.note(uid(72), h.policy["approver"], "撤回")
        row.update(author_type="member", parent_id=quote["comment"])
        with self.assertRaises(ValueError):
            h.claim()
