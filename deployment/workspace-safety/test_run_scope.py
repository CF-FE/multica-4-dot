import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid

import run_scope as scope


class ScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws, self.run, self.agent, self.issue, self.project = (str(uuid.uuid4()) for _ in range(5))
        self.cwd = self.root / ("demo-" + self.ws[-12:]) / ("test-1-" + self.run[-12:]) / "worktree"
        self.cwd.mkdir(parents=True)
        self.env = dict(MULTICA_TASK_ID=self.run, MULTICA_WORKSPACE_ID=self.ws,
                        MULTICA_AGENT_ID=self.agent, MULTICA_TASK_WORKSPACES_ROOT=str(self.root))
        self.owner = self.cwd.parent / ".task_owner"
        self.owner.write_text(json.dumps(dict(task_id=self.run, workspace_id=self.ws)))
        (self.cwd.parent / ".managed_env.json").write_text(json.dumps(dict(
            managed_by="multica-daemon-managed-env", agent_id=self.agent,
            issue_id=self.issue, workspace_id=self.ws)))
        self.row = dict(id=self.run, agent_id=self.agent, workspace_id=self.ws,
                        issue_id=self.issue, status="running", work_dir=str(self.cwd))

    def test_native_identity(self):
        self.assertEqual(scope.identity(self.cwd, self.env)["issue_id"], self.issue)
        for bad in (dict(self.env, MULTICA_TASK_ID=self.agent), dict(self.env, MULTICA_AGENT_ID=self.run),
                    dict(self.env, MULTICA_TASK_WORKSPACES_ROOT=str(self.root.parent))):
            with self.assertRaises(scope.Stop):
                scope.identity(self.cwd, bad)
        self.owner.write_text("{}")
        with self.assertRaises(scope.Stop):
            scope.identity(self.cwd, self.env)

    def test_reused_or_redirected_workspace(self):
        old = self.cwd.parent.with_name("test-1-0123456789ab")
        self.cwd.parent.rename(old)
        with self.assertRaises(scope.Stop):
            scope.identity(old / "worktree", self.env)
        if os.name != "nt":
            self.cwd.parent.symlink_to(old, target_is_directory=True)
            with self.assertRaises(scope.Stop):
                scope.identity(self.cwd, self.env)

    def test_first_run_only(self):
        ctx = scope.identity(self.cwd, self.env)
        scope.check_run(ctx, [self.row])
        for runs in ([], [dict(self.row, status="completed")], [dict(self.row, work_dir=str(self.root))],
                     [self.row, dict(self.row, id=self.agent, status="completed")]):
            with self.assertRaises(scope.Stop):
                scope.check_run(ctx, runs)

    def test_active_queue_omits_final_directory(self):
        ctx = scope.identity(self.cwd, self.env)
        row = self.row.copy()
        del row["work_dir"]
        scope.check_run(ctx, [row])
        with self.assertRaises(scope.Stop):
            scope.check_run(ctx, [dict(row, id=self.agent)])

    def test_child_temp_and_overflow(self):
        before = dict(os.environ)
        first = scope.scratch(self.cwd)
        second = scope.scratch(self.cwd)
        self.assertNotEqual(first, second)
        data = scope.capture(first, [scope.sys.executable, "-IB", str(Path(scope.__file__).resolve()), "_probe"])
        self.assertEqual(data, scope.PAYLOAD)
        self.assertEqual(before, dict(os.environ))
        self.assertTrue((first / "stdout").is_file())
        with self.assertRaises(FileExistsError):
            scope.capture(first, ["unused"])

    def test_child_error_and_oversize(self):
        for cmd in ("import sys;sys.exit(4)", "print('a'*100)"):
            with self.assertRaises(scope.Stop):
                scope.capture(scope.scratch(self.cwd), [scope.sys.executable, "-IB", "-c", cmd], limit=50)

    def test_metadata_only(self):
        cid = str(uuid.uuid4())
        record = dict(id=cid, issue_id=self.issue, author_id=self.agent, content="private",
                      revision=1, attachments=[dict(filename="private")])
        parent = dict(id=self.issue, project_id=self.project, workspace_id=self.ws)
        ctx = scope.identity(self.cwd, self.env)
        with patch.object(scope, "native", side_effect=[parent, parent, [record]]) as mock:
            result = scope.reference(ctx, self.issue, cid)
            mock.assert_called_with(ctx, "issue", "comment", "list", self.issue, "--thread", cid, "--tail", "0")
        self.assertEqual(result["comment"], cid)
        self.assertNotIn("private", json.dumps(result))
        reply = dict(record, id=str(uuid.uuid4()), parent_id=cid)
        with patch.object(scope, "native", side_effect=[parent, parent, [record]]) as mock:
            with self.assertRaises(scope.Stop):
                scope.reference(ctx, self.issue, reply["id"])
            self.assertEqual(mock.call_count, 3)
        with patch.object(scope, "native", side_effect=[parent, parent, [record, reply]]) as mock:
            self.assertEqual(scope.reference(ctx, self.issue, reply["id"], thread=True)["comment"], reply["id"])
            mock.assert_called_with(ctx, "issue", "comment", "list", self.issue, "--thread", reply["id"])
        with patch.object(scope, "native", side_effect=[parent, dict(parent, project_id=cid)]) as mock:
            with self.assertRaises(scope.Stop):
                scope.reference(ctx, self.issue, cid)
            self.assertEqual(mock.call_count, 2)
