import json
from unittest import IsolatedAsyncioTestCase

from deployment.hindsight import squad_index as si


class LeaderUpdates(IsolatedAsyncioTestCase):
    def setUp(self):
        self.original = "previous evidence"
        self.note = "note"
        self.row = {"id": self.note, "issue_id": "card", "source_task_id": "run", "author_type": "agent",
                    "author_id": "dev-lead", "content": si.PREFIX + "dev\n" + json.dumps(
                        dict(base_sha256=si.digest(self.original), commit="a"*40, addition="new evidence"))}
        self.doc = dict(bank_id=si.BANK, id=si.ROUTES["dev"][1], original_text=self.original, tags=["existing"],
                        document_metadata={"original": "kept"}, retain_params={"context": "source context"})
        self.writes = []
        self.reply_lost = False
        self.run_state = "running"
        self.run_agent = "dev-lead"

    def get(self, *args):
        if args[:2] == ("squad", "get"):
            team = next(key for key, route in si.ROUTES.items() if route[0] == args[2])
            return dict(id=si.ROUTES[team][0], leader_id=team+"-lead", workspace_id=si.WORKSPACE)
        if args[:3] == ("issue", "comment", "list"):
            return [self.row]
        if args[:2] == ("issue", "runs"):
            return [dict(id="run", agent_id=self.run_agent, issue_id="card", workspace_id=si.WORKSPACE, status=self.run_state)]
        return dict(id="card", project_id="business", workspace_id=si.WORKSPACE)

    async def upstream(self, tool, args, timeout):
        if tool == "get_document":
            return self.doc, False
        if tool == "retain":
            self.writes.append(args)
            self.assertEqual(args["update_mode"], "append")
            self.doc.update(original_text=self.doc["original_text"]+"\n"+args["content"], document_metadata=args["metadata"])
            if self.reply_lost:
                raise TimeoutError("lost response")
            return {"operation_id": args["operation_id"]}, False
        return {"operation_id": args["operation_id"], "status": "completed" if self.writes else "not_found"}, False

    def apply(self, team="dev", agent="dev-lead"):
        return si.maintain(team, "card", self.note, agent, "run", self.get, self.upstream)

    async def test_current_appointment_and_note_scope(self):
        for team, agent in [("qa", "dev-lead"), ("dev", "old-lead")]:
            with self.assertRaises(ValueError):
                await self.apply(team, agent)
        for field, bad in [("issue_id","other"), ("author_id","other"), ("source_task_id","other"),
                           ("author_type","user"), ("content",self.row["content"].replace("v1 dev","v1 qa")),
                           ("content",self.row["content"].replace('"commit":','"bank_id":"other","commit":'))]:
            with self.subTest(field=field):
                saved=self.row[field]
                self.row[field]=bad
                with self.assertRaises(ValueError):
                    await self.apply()
                self.row[field]=saved
        self.run_state = "completed"
        with self.assertRaises(ValueError):
            await self.apply()
        self.assertEqual(self.writes, [])

    async def test_stale_candidate_and_wrong_document(self):
        self.doc["original_text"] = "changed concurrently"
        with self.assertRaises(ValueError):
            await self.apply()
        self.doc["id"] = "not-the-canonical-id"
        with self.assertRaises(ValueError):
            await self.apply()
        self.assertEqual(self.writes, [])

    async def test_ops_leader_can_only_append_to_ops_document(self):
        self.run_agent = "ops-lead"
        self.row.update(author_id="ops-lead", content=self.row["content"].replace("v1 dev", "v1 ops"))
        for team, agent in [("qa", "ops-lead"), ("dev", "ops-lead"), ("ops", "ordinary-member"),
                            ("ops", "ops-lead")]:  # still pointing at the dev document
            with self.assertRaises(ValueError):
                await self.apply(team, agent)
        self.assertEqual(self.writes, [])
        self.doc["id"] = si.ROUTES["ops"][1]
        self.assertEqual((await self.apply("ops", "ops-lead"))["status"], "completed")
        self.assertEqual(self.writes[0]["document_id"], "ops-squad-host-operations")

    async def test_update_and_replay(self):
        self.assertEqual((await self.apply())["status"], "completed")
        self.assertEqual((await self.apply())["status"], "completed")
        self.assertEqual(len(self.writes), 1)
        w = self.writes[0]
        self.assertEqual((w["bank_id"],w["document_id"],w["content"]),
                         (si.BANK,si.ROUTES["dev"][1],"new evidence"))
        self.assertEqual((w["tags"], w["metadata"]["original"], w["context"]), (["existing"], "kept","source context"))

    async def test_unknown_submission_reconciles_before_any_new_write(self):
        self.reply_lost = True
        with self.assertRaises(TimeoutError):
            await self.apply()
        self.assertEqual((await self.apply())["status"], "completed")
        self.assertEqual(len(self.writes), 1)
