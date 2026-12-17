"""Isolated checks for operator scope and minimized projection."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from email.message import Message
from cloud_board import VIEWER, events, FIELDS, session


class Visibility(unittest.TestCase):
    def setUp(self):
        self.rules = {n: dict(workspace="w", project=n, issue="i"+n) for n in ("a", "b")}
        self.visible = set(self.rules)
        self.viewer = VIEWER

    def read(self, ws, resource, verb, key):
        if resource == "user":
            return dict(id=self.viewer)
        if resource == "project":
            if key not in self.visible:
                raise PermissionError()
            return dict(id=key, workspace_id=ws, visibility="workspace", archived_at=None, title="同名")
        return dict(id=key, workspace_id=ws, project_id=key[1:], title="title", identifier="test")

    def rows(self, allowed):
        return [dict(dict.fromkeys(FIELDS), scope=n, workspace_id="w", project_id=n, issue_id="i"+n)
                for n in allowed]

    def test_browser_only(self):
        headers = Message()
        for value in ("", "multica_auth=mul_x", "multica_auth=mat_y", "other=a.b.c",
                      "multica_auth=a.b.c; multica_auth=d.e.f"):
            headers["Cookie"] = value
            with self.assertRaises(PermissionError):
                session(headers)
            del headers["Cookie"]
        headers["Cookie"] = "irrelevant=drop; multica_auth=a.b.c"
        self.assertEqual(session(headers), "multica_auth=a.b.c")
        headers["Authorization"] = "Bearer other"
        with self.assertRaises(PermissionError):
            session(headers)

    def test_recheck(self):
        project = Mock(side_effect=self.rows)
        self.assertEqual(len(events(self.rules, read=self.read, fetch=project)["events"]), 2)
        self.visible.remove("b")
        self.assertEqual(events(self.rules, read=self.read, fetch=project)["events"][0]["project_id"], "a")
        self.assertEqual(set(project.call_args.args[0]), {"a"})
        self.viewer = "other"
        with self.assertRaises(PermissionError):
            events(self.rules, read=self.read, fetch=project)
        self.assertEqual(project.call_count, 2)

    def test_minimize(self):
        first = self.rows(["a"])[0]
        for extra in [dict(token="secret"), dict(issue_id="other"), dict(project_id="b")]:
            with self.assertRaises(ValueError):
                events(self.rules, read=self.read, fetch=lambda _: [first | extra])
        self.visible.remove("b")
        with self.assertRaises(PermissionError):
            events(self.rules, read=self.read, fetch=lambda _: self.rows(["b"]))
        with self.assertRaises(RuntimeError):
            events(self.rules, read=self.read, fetch=Mock(side_effect=RuntimeError()))
        with self.assertRaises(PermissionError):
            events(self.rules, read=self.read, fetch=lambda _: [])

    def test_truncated(self):
        result = events(self.rules, read=self.read, fetch=lambda _: self.rows(["a"] * 501))
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["events"]), 500)


if __name__ == "__main__":
    unittest.main()
