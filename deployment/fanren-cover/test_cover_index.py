"""Disposable filesystem and native fixtures. No real task identity or writes."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cover_index as writer
from test_assets import image, uid


class Index(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()/"cover-guard"
        self.home.mkdir()
        policy = dict(workspace=uid(1), project=uid(2), designer=uid(3), lead=uid(4))
        (self.home/"policy.json").write_text(json.dumps(policy))
        self.folder = self.home.parent/"clou121-1106/inputs"
        self.folder.mkdir(parents=True)
        self.path = self.folder/writer.INDEX
        self.actor = dict(issue=uid(5), agent=uid(6), workspace=uid(1), project=uid(2))
        self.project = dict(id=uid(2), workspace_id=uid(1), lead_type="agent", lead_id=uid(4))
        self.issue = dict(id=uid(5), workspace_id=uid(1), project_id=uid(2), identifier="CLOU-121",
                          assignee_type="agent", assignee_id=uid(6), status="in_progress")
        self.guard = Mock()
        self.rule = dict(id="native_test", purpose="episode_cover_only", authorization_source=uid(8),
                         review_ref=dict(id=uid(9)), executions=[uid(7)])
        self.guard.resolve.return_value = self.actor, None, [self.rule]
        self.guard.operation.return_value = uid(7)
        self.guard.run_attested.side_effect = lambda action, subject, effect, *, context: effect(uid(7), uid(8), uid(9))
        for mock in (patch.object(writer, "HERE", self.home),
                     patch.object(writer, "native", side_effect=self.native),
                     patch.object(writer, "attachment", side_effect=lambda *_:self.png)):
            mock.start()
            self.addCleanup(mock.stop)
        self.candidate(16)

    def native(self, _, cmd, sub, *args):
        if cmd == "project":
            return self.project
        return self.issue if sub == "get" else [self.row]

    def candidate(self, version):
        self.png = image(1254, 1254, version)
        self.row = dict(id=uid(100+version), issue_id=uid(5), author_id=uid(3), author_type="agent",
                        revision=1, content=f"r{version} 高清 {writer.digest(self.png)}",
                        attachments=[dict(id=uid(200+version), size_bytes=len(self.png))])
        self.args = ("11-06", f"r{version}", uid(100+version), uid(200+version), self.guard)

    def test_publish_and_reconcile(self):
        plan, = writer.run("plan", *self.args)
        self.guard.run_attested.assert_not_called()
        self.assertFalse(self.path.exists())
        first = writer.run("apply", *self.args)
        self.assertEqual(self.guard.run_attested.call_args.args[:2], ("cover.adopt", plan))
        old = self.path.read_bytes()
        self.assertEqual(writer.run("apply", *self.args)["status"], "already_indexed")
        self.guard.run_attested.assert_called_once()
        self.candidate(17)
        writer.run("apply", *self.args)
        self.assertEqual((self.folder/f'assembly-input-index.{first["index_sha"]}.json').read_bytes(), old)
        data = json.loads(self.path.read_bytes())
        self.assertEqual(data["package_args"]["--cover-comment"], uid(8))
        self.assertEqual(data["cover"]["quality_review_comment_id"], uid(9))
        self.assertEqual((self.folder/"cover-r17.png").read_bytes(), self.png)

    def test_missing_permission_or_foreign(self):
        self.guard.run_attested.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            writer.run("apply", *self.args)
        self.guard.run_attested.reset_mock()
        for target, key in ((self.rule, "purpose"), (self.row, "author_id"), (self.project, "lead_id"),
                            (self.issue, "assignee_id"), (self.row, "content")):
            with patch.dict(target, {key:"wrong"}), self.assertRaises(PermissionError):
                writer.run("apply", *self.args)
        self.guard.run_attested.assert_not_called()
        self.assertFalse(list(self.folder.iterdir()))

    def test_attested_writer_binding(self):
        for i in (7, 8, 9):
            def wrong(action, subject, effect, *, context):
                self.assertIs(context, self.guard.resolve.return_value)
                effect(*(uid(999 if i == n else n) for n in (7, 8, 9)))
            self.guard.run_attested.side_effect = wrong
            with self.assertRaises(PermissionError):
                writer.run("apply", *self.args)
        self.assertEqual(self.guard.resolve.call_count, 3)
        self.assertFalse(list(self.folder.iterdir()))

    def test_interrupted_return(self):
        def lose(action, subject, effect, *, context):
            effect(uid(7), uid(8), uid(9))
            raise TimeoutError()
        self.guard.run_attested.side_effect = lose
        with self.assertRaises(TimeoutError):
            writer.run("apply", *self.args)
        self.assertEqual(writer.run("apply", *self.args)["status"], "already_indexed")
        self.guard.run_attested.assert_called_once()

    def test_changed_during_authorization(self):
        def collide(action, subject, effect, *, context):
            self.path.write_bytes(b"{}")
            effect(uid(7), uid(8), uid(9))
        self.guard.run_attested.side_effect = collide
        with self.assertRaises(PermissionError):
            writer.run("apply", *self.args)
        self.assertEqual(self.path.read_bytes(), b"{}")
        self.assertFalse((self.folder/"cover-r16.png").exists())


if __name__ == "__main__":
    unittest.main()
