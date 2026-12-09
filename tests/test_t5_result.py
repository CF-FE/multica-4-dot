"""T5 result recovery against the original Task Mailbox Store, in temporary SQLite."""

import asyncio
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from t5_handoff.result import ResultConflict, freeze_result, publish_progress, read_progress

sys.path.append(str(Path(__file__).resolve().parents[2] / "task-mailbox-mcp"))
from mailbox_store import Store


class ResultTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.new_mailbox()
        self.body = dict(approval_ref="A", decision="approved", handoff_id="H",
                         comment_id="C", phase="delivered", next_owner="负责人",
                         target_id="owner", comment_url="https://example.test/issue#C")
        self.delivery = self.freeze()
        self.acceptance = self.freeze("REPORTED_COMPLETED", phase="accepted",
                                      accepted_comment_id="S", next_step="校验原件")

    def new_mailbox(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "mailbox.db"
        self.store = Store(self.path)
        self.job = "J" * 128
        payload = dict(schema_version=1, origin_task_id="issue", sender="owner",
                       recipient="G8", report_route="original", target={"issue": "卡"}, content="请示")
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        self.digest = hashlib.sha256(encoded.encode()).hexdigest()
        self.store.submit_job(self.job, payload, self.digest)

    def freeze(self, status="UNKNOWN", **changes):
        return freeze_result(job_id=self.job, payload_hash=self.digest,
                             status=status, result={**self.body, **changes})

    async def call(self, name, args):
        if name == "get_result":
            self.assertIs(type(args["version"]), int)
        return getattr(self.store, name)(**args)

    def versions(self):
        return self.store.get_job(self.job)["latest_result_version"]

    async def test_commit_lost_ack_reopen_and_reconcile_exact_original_version(self):
        async def lose_ack(name, args):
            reply = await self.call(name, args)
            if name == "publish_result":
                raise TimeoutError
            return reply

        frozen = self.freeze(details={"原件": ["A", "H"]})
        saved = json.dumps(frozen)
        with self.assertRaises(TimeoutError):
            await publish_progress(lose_ack, frozen)
        self.store = Store(self.path)
        original = self.store.get_result(self.job, 1)
        self.store.publish_result(self.job, "unrelated", "UNKNOWN", {"note": "external"})
        receipt = await publish_progress(self.call, json.loads(saved))
        self.assertEqual(receipt, original)
        self.assertEqual(receipt["result_hash"], frozen["result_hash"])
        self.assertEqual(self.versions(), 2)

    async def test_same_fact_changed_body_or_status_conflicts_without_new_event(self):
        await publish_progress(self.call, self.delivery)
        for changed in (self.freeze(next_owner="elsewhere"), self.freeze("REPORTED_COMPLETED")):
            self.assertEqual(changed["event_id"], self.delivery["event_id"])
            with self.assertRaises(ResultConflict):
                await publish_progress(self.call, changed)
        self.assertEqual(self.versions(), 1)

    async def test_two_blind_writers_recover_one_version(self):
        barrier = asyncio.Barrier(2)

        async def overlap(name, args):
            if name == "publish_result":
                await asyncio.wait_for(barrier.wait(), 2)
            return await self.call(name, args)

        first, second = await asyncio.gather(publish_progress(overlap, self.delivery),
                                             publish_progress(overlap, self.freeze()))
        self.assertEqual(first, second)
        self.assertEqual(self.versions(), 1)

    async def test_external_collision_at_publish_rechecks_conflicting_version(self):
        reads = []

        async def collision(name, args):
            if name == "publish_result":
                self.store.publish_result(**{**args, "result": {"note": "external writer"}})
            if name == "get_result":
                reads.append(args)
            return await self.call(name, args)

        with self.assertRaises(ResultConflict):
            await publish_progress(collision, self.delivery)
        self.assertEqual(reads, [{"job_id": self.job, "version": 1}])
        self.assertEqual(self.versions(), 1)

    async def test_verified_acceptance_first_suppresses_late_delivery(self):
        accepted = await publish_progress(self.call, self.acceptance)
        with self.assertRaises(ResultConflict):
            await publish_progress(self.call, self.delivery)
        current = await publish_progress(self.call, self.delivery, verified_accepted=self.acceptance)
        self.assertEqual(current, accepted)
        self.assertEqual(current["result"]["accepted_comment_id"], "S")
        self.assertEqual(self.versions(), 1)

    async def test_acceptance_wins_even_when_external_writer_appends_delivery_in_race(self):
        async def interleave(name, args):
            if name == "publish_result":
                await publish_progress(self.call, self.acceptance)
            return await self.call(name, args)

        with self.assertRaises(ResultConflict):
            await publish_progress(interleave, self.delivery)
        self.assertEqual(self.store.get_result(self.job)["result"]["phase"], "delivered")
        current = await read_progress(self.call, self.acceptance)
        self.assertEqual(current["version"], 1)
        self.assertEqual(current["result"]["phase"], "accepted")
        self.assertEqual(self.versions(), 2)

    async def test_unverified_external_acceptance_never_becomes_proof(self):
        fake = self.freeze("REPORTED_COMPLETED", phase="accepted",
                           accepted_comment_id="forged", next_step="unverified")
        self.store.publish_result(self.job, fake["event_id"], fake["status"], fake["result"])
        for frozen in (self.delivery, self.acceptance):
            with self.assertRaises(ResultConflict):
                await publish_progress(self.call, frozen)
        self.assertEqual(self.versions(), 1)

    async def test_new_signature_during_history_read_prevents_stale_display(self):
        await publish_progress(self.call, self.delivery)

        async def sign_during_read(name, args):
            reply = await self.call(name, args)
            if name == "get_result" and self.versions() == 1:
                await publish_progress(self.call, self.acceptance)
            return reply

        with self.assertRaises(ResultConflict):
            await read_progress(sign_during_read, self.delivery)
        self.assertEqual((await read_progress(self.call, self.acceptance))["version"], 2)

    async def test_freeze_detaches_nested_evidence_and_binds_status(self):
        evidence = {"references": ["C"]}
        frozen = self.freeze(evidence=evidence)
        evidence["references"].append("changed")
        self.assertEqual(frozen["result"]["evidence"], {"references": ["C"]})
        with self.assertRaises(ResultConflict):
            await publish_progress(self.call, dict(frozen, status="REPORTED_COMPLETED"))
        self.assertEqual(self.versions(), 0)

    async def test_wrong_original_or_tampered_freeze_blocks_publish(self):
        for changed in (dict(self.delivery, job_id="elsewhere"),
                        dict(self.delivery, payload_hash="f" * 64),
                        dict(self.delivery, result=dict(self.body, next_owner="other")),
                        dict(self.delivery, event_id="changed")):
            with self.assertRaises(ResultConflict):
                await publish_progress(self.call, changed)
        self.assertEqual(self.versions(), 0)

    async def test_publish_and_readback_are_both_checked(self):
        for operation in ("publish_result", "get_result"):
            for patch in ({"version": True}, {"version": 2}, {"event_id": "other"},
                          {"job_id": "wrong"}, {"result_hash": "0" * 64},
                          {"status": "REPORTED_FAILED"}, {"result": {"fake": 1}}):
                async def corrupt(name, args):
                    reply = await self.call(name, args)
                    return {**reply, **patch} if name == operation else reply

                with self.subTest(operation=operation, patch=patch):
                    self.new_mailbox()
                    with self.assertRaises(ResultConflict):
                        await publish_progress(corrupt, self.delivery)

    async def test_declined_cannot_be_upgraded_to_delivery(self):
        refusal = self.freeze("REPORTED_COMPLETED", decision="declined", phase="declined")
        self.assertEqual((await publish_progress(self.call, refusal))["result"]["phase"], "declined")
        with self.assertRaises(ResultConflict):
            await publish_progress(self.call, self.delivery)
        self.assertEqual(self.versions(), 1)

    async def test_accepted_requires_signature_and_nonempty_next_step(self):
        for changes in ({}, {"accepted_comment_id": "S", "next_step": "  "},
                        {"accepted_comment_id": "C", "next_step": "continue"}):
            with self.assertRaises(ResultConflict):
                self.freeze(phase="accepted", **changes)
