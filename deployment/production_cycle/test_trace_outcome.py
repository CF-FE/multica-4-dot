import unittest
from handoff_trace import trace
from outcome import summarize


class Trace(unittest.TestCase):
    def setUp(self):
        self.card = dict(id="i", workspace_id="w")
        self.note = dict(id="n", issue_id="i", type="comment", revision=1, author_id="review",
                         author_type="agent")
        self.repair = dict(self.note, id="supplement", parent_id="n", content="[@lead](mention://agent/l)")
        self.reply = dict(self.note, id="reply", author_id="l", parent_id="supplement", source_task_id="r")
        self.run = dict(id="r", workspace_id="w", issue_id="i", agent_id="l",
                        trigger_comment_id="other", delivered_comment_ids=["supplement"], status="running")

    def phase(self, runs, *more):
        return trace(self.card, [self.note, self.repair, *more], runs, "n", "l")["phase"]

    def test_delivery_and_repair(self):
        self.assertEqual(self.phase([]), "unconfirmed")
        self.assertEqual(self.phase([self.run]), "running")
        self.assertEqual(self.phase([dict(self.run, status="waiting_local_directory")]), "waiting")
        self.run.update(status="completed")
        self.assertEqual(self.phase([self.run]), "run_without_reply")
        self.assertEqual(self.phase([self.run], self.reply), "reply_linked")
        self.assertEqual(self.phase([self.run, dict(self.run, id="extra")]), "multiple_runs")
        self.assertEqual(self.phase([self.run], dict(self.reply, author_id="other")), "run_without_reply")
        self.assertEqual(self.phase([self.run], dict(self.reply, source_task_id="x")), "reply_unverified")

    def test_direct_and_foreign(self):
        self.run.update(trigger_comment_id="n", delivered_comment_ids=[])
        self.assertEqual(self.phase([self.run], dict(self.reply, parent_id="n")), "reply_linked")
        for key in ("agent_id", "workspace_id", "issue_id"):
            self.assertEqual(self.phase([dict(self.run, **{key:"other"})]), "unconfirmed")
        self.note["issue_id"] = "other"
        with self.assertRaises(ValueError):
            self.phase([])


class Outcome(unittest.TestCase):
    def test_observation_is_not_adoption(self):
        key = dict(registration_id="r", project_id="p", artifact_version="v")
        item = dict(registration_id="r", project_id="p", application_artifact_version="v",
                    outcome="not_met", revision=1, verification=dict(event_id="e"))
        receipt = dict(observation=item, current=True)
        self.assertEqual(summarize(key, "not_met", None, 0)["status"], "no_observation")
        self.assertEqual(summarize(key, "pending", None, 0)["status"], "awaiting_result")
        self.assertEqual(summarize(key, "not_met", receipt, 1)["status"], "reconcile_outbox")
        for _ in range(2):
            facts = summarize(key, "not_met", receipt, 0)
            self.assertEqual(facts["status"], "observation_acknowledged")
            self.assertNotIn("accepted", facts)
        self.assertEqual(summarize(key, "met", receipt, 0)["status"], "reconcile")
        self.assertEqual(summarize(key, "not_met", dict(receipt, current=False), 0)["status"], "reconcile")
        for field in ("project_id", "registration_id", "application_artifact_version"):
            with self.assertRaises(ValueError):
                summarize(key, "not_met", dict(receipt, observation=dict(item, **{field:"other"})), 0)
