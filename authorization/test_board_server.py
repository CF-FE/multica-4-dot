"""Isolated checks for operator scope and minimized projection."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from email.message import Message
from unittest.mock import patch
from cloud_board import events, FIELDS, session, coverage


class Connector(unittest.TestCase):
    def test_read_diagnostics(self):
        import read_api
        import subprocess
        for err, expected in [(TimeoutError(), 504), (subprocess.TimeoutExpired("sql", 1), 504),
                              (ConnectionError(), 503), (KeyError("private"), 502),
                              (RuntimeError("private"), 500)]:
            self.assertEqual(read_api.failure_status(err), expected)
        with patch.object(read_api.native.http.client, "HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            for status in (401,403,404):
                response.status = status
                self.assertIsNone(read_api.native.get("token", {"workspace":"w"}, "/api/me", 30, diagnostic=True))
            response.status = 503
            with self.assertRaises(ConnectionError):
                read_api.native.get("token", {"workspace":"w"}, "/api/me", 30, diagnostic=True)
            self.assertIsNone(read_api.native.get("token", {"workspace":"w"}, "/api/me", 30))

    def test_bound_read(self):
        import read_api
        import protocol
        import json
        from uuid import uuid4
        viewer=str(uuid4())
        scope="example"
        cfg=dict(id=scope,workspace="w",project="p",issue="i",action="a",level=2,purpose="use",
                 anchors={},agent="u",decision_id="d",independent=True,valid_from=None,
                 valid_until=None,max_uses=1,candidate="c")
        grant=dict(scope=scope,workspace_id="w",project_id="p",issue_id="i",connector=[viewer])
        body=json.dumps(dict(viewer=viewer,scopes=[scope])).encode()
        row=dict(dict.fromkeys(FIELDS),workspace_id="w",project_id="p",issue_id="i",scope=scope,
                 action="a",level="L2",purpose="use")
        with (patch.dict(protocol.RULES,{scope:cfg},clear=True),
              patch.object(Path,"read_bytes",return_value=json.dumps([grant]).encode()) as config,
              patch.object(read_api.native,"get",return_value=json.dumps({"id":viewer}).encode()) as me,
              patch.object(read_api.native,"allowed",return_value=True) as allowed,
              patch.object(read_api.subprocess,"run") as db):
            db.return_value.stdout=(json.dumps(row)+'\n{"signal_present":false}').encode()
            self.assertEqual(read_api.read("synthetic",body)["events"],[row])
            self.assertIn("channel=connector",db.call_args.args[0])
            self.assertIsNone(read_api.read("mat_fake",body))
            allowed.return_value=False
            self.assertIsNone(read_api.read("synthetic",body))
            allowed.return_value=True
            me.return_value=b'{"id":"other"}'
            self.assertIsNone(read_api.read("synthetic",body))
            me.return_value=json.dumps({"id":viewer}).encode()
            config.return_value=b"[]"
            self.assertIsNone(read_api.read("synthetic",body))
            db.assert_called_once()


class Visibility(unittest.TestCase):
    def setUp(self):
        self.rules = {n: dict(workspace="w", project=n, issue="i"+n, action="act",level=2,purpose="test") for n in ("a", "b")}
        self.visible = set(self.rules)
        self.viewer = "viewer"
        self.grants = [dict(scope=k,workspace_id="w",project_id=k,issue_id="i"+k,
                            workspace_slug="example",board=[self.viewer]) for k in self.rules]
        config = patch("cloud_board.readers",return_value=self.grants)
        config.start()
        self.addCleanup(config.stop)

    def read(self, ws, resource, verb, key):
        if resource == "user":
            return dict(id=self.viewer)
        if resource == "project":
            if key not in self.visible:
                raise PermissionError()
            return dict(id=key, workspace_id=ws, visibility="workspace", archived_at=None, title="同名")
        return dict(id=key, workspace_id=ws, project_id=key[1:], title="title", identifier="test")

    def rows(self, allowed, viewer=None):
        return self.wrap([dict(dict.fromkeys(FIELDS), scope=n, workspace_id="w", project_id=n, issue_id="i"+n)
                for n in allowed])

    def wrap(self, rows):
        return rows, [[n,"w",n,"i"+n,"act","2",[]] for n in set(r["scope"] for r in rows)]

    def test_coverage(self):
        grants = {"a":("Project","A","Test","example")}
        entry = dict(scope="a",workspace_id="w",project_id="a",issue_id="ia",action="act",
                     state="partial",resource="test",token="never")
        result = coverage(grants,self.rules,[entry,dict(entry,scope="b")])
        self.assertEqual(len(result),1)
        self.assertNotIn("token",result[0])
        unbound = coverage(grants,self.rules,[dict(entry,action="media.publish",purpose="injected",permission="approved")])[0]
        self.assertEqual(unbound["permission"],"no_matching_grant")
        self.assertEqual(unbound["level"],"L3")
        self.assertIsNone(unbound["purpose"])
        self.assertEqual(result[0]["permission"],"UNKNOWN")
        for extra in (dict(project_id="b"),dict(action="other"),dict(state="verified")):
            with self.assertRaises(ValueError):
                coverage(grants,self.rules,[entry|extra])
        with patch("cloud_board.coverage",return_value=result):
            payload = events(self.rules,read=self.read,fetch=lambda *_: ([],self.wrap([entry])[1]))
            self.assertEqual(payload["events"],[])
            self.assertEqual(payload["coverage"],result)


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

    def test_no_implicit_grant(self):
        self.grants.pop()
        self.assertEqual([r["scope"] for r in events(self.rules,read=self.read,fetch=self.rows)["events"]],["a"])
        self.grants[0]["project_id"]="b"
        with self.assertRaises(PermissionError):
            events(self.rules,read=self.read,fetch=self.rows)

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
        first = self.rows(["a"])[0][0]
        for extra in [dict(token="secret"), dict(issue_id="other"), dict(project_id="b")]:
            with self.assertRaises(ValueError):
                events(self.rules, read=self.read, fetch=lambda *_: self.wrap([first | extra]))
        self.visible.remove("b")
        with self.assertRaises(PermissionError):
            events(self.rules, read=self.read, fetch=lambda *_: self.rows(["b"]))
        with self.assertRaises(RuntimeError):
            events(self.rules, read=self.read, fetch=Mock(side_effect=RuntimeError()))
        with self.assertRaises(PermissionError):
            events(self.rules, read=self.read, fetch=lambda *_: ([],[]))

    def test_delegation_visibility(self):
        rows, visible = self.rows(["a"])
        visible[0][-1].append(dict(scope="a",status="pending"))
        read = lambda: events(self.rules,read=self.read,fetch=lambda *_: (rows,visible))
        self.assertEqual(read()["delegations"][0]["project_id"],"a")
        for extra in [dict(scope="b"),dict(reason="private")]:
            visible[0][-1]=[dict({"scope":"a"},**extra)]
            with self.assertRaises(ValueError):
                read()

    def test_truncated(self):
        result = events(self.rules, read=self.read, fetch=lambda *_: self.rows(["a"] * 501))
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["events"]), 500)


if __name__ == "__main__":
    unittest.main()
