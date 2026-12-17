import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from uuid import uuid4

from multica_backend import authorization_read as ar
from multica_backend.gateway import Gateway, Instance, Workspace, TOOL_CATALOG
from multica_backend.multica_api import MulticaAPIError


class ReadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.viewer, self.scope = str(uuid4()), "sample.binding"
        self.card = dict(instance_id="tencent", workspace_id=str(uuid4()), project_id=str(uuid4()), issue_id=str(uuid4()))
        self.grant = dict(self.card, scope=self.scope, connector=[self.viewer])
        self.config = Path(temp.name) / "readers.json"
        self.config.write_text(json.dumps([self.grant]))
        config = patch.object(ar, "READERS", self.config)
        config.start()
        self.addCleanup(config.stop)
        instance = Instance("http://10.207.56.3:3000", self.viewer, "secret", True, frozenset({"owner"}),
                            {self.card["workspace_id"]: Workspace("test", None, None)}, frozenset())
        self.g = Gateway({"tencent": instance, "alias": instance}, Path(temp.name))
        reader = patch.object(self.g, "_reader")
        self.native = reader.start().return_value
        self.addCleanup(reader.stop)
        fetch = patch.object(ar, "fetch")
        self.live_fetch = ar.fetch
        self.fetch = fetch.start()
        self.addCleanup(fetch.stop)
        self.eid = str(uuid4())
        base = dict(self.card, scope=self.scope, action="representative.register", level="L2",
                    purpose="x", status="active", at="2026-01-01T00:00:00Z", execution_id=None,
                    event_id="a", reason=None, remaining=0, kind="baseline", ticket="secret")
        self.fetch.return_value = dict(flags=dict(attestation_present=False, signal_present=True), events=[base, dict(base, kind="execution", execution_id=self.eid,
                                                        status="registered", event_id="b")],
                                      sources=[str(uuid4())], binding=dict(decision_id="id", agent="a",
                                      candidate="ver", valid_from=base["at"], valid_until=None,
                                      independent=True, max_uses=1, token="secret"))

    def call(self, name="list_authorization_events", **kw):
        args = dict(self.card, **kw)
        if not name.startswith("list_"):
            args["scope"] = self.scope
        return self.g.call("owner", name, args)

    def test_discover_current_scope(self):
        description = next(t["description"] for t in TOOL_CATALOG if t["name"] == "get_authorization")
        self.assertIn("list_authorizations", description)
        self.assertNotRegex(description, r"\b[a-z]+\.p[0-9]+\b")
        self.assertNotRegex(description, r"grant_[a-f0-9]{16,}")
        listed = self.call("list_authorizations", action="representative.register")
        self.assertTrue(listed["complete"])
        item, = listed["items"]
        result = self.g.call("owner", "get_authorization", dict(self.card, scope=item["scope"]))
        self.assertEqual(result["applicability"]["scope"], item["scope"])

    def test_delegation_scope(self):
        def read():
            return self.call("get_authorization")["delegation"]
        flags = self.fetch.return_value["flags"]
        self.assertEqual(read()["state"], "not_collected")
        flags["delegation"] = None
        self.assertEqual(read()["state"], "UNKNOWN")
        flags["delegation"] = {"state": "none"}
        self.assertEqual(read()["state"], "none")
        row = dict(state="recorded", scope=self.scope, scope_kind="project", principal=str(uuid4()),
                   delegate="delegate", approver="delegate", revision=2, request_revision=1,
                   request_id=str(uuid4()), decision="approve", status="revoked", impact="stop_and_reconcile",
                   reason="private", token="secret", remaining=12)
        flags["delegation"] = row
        result = read()
        self.assertEqual(result["status"], "revoked")
        self.assertFalse(set(result) & {"token", "reason", "remaining"})
        row["scope"] = "other"
        self.assertNotIn("delegation", self.call("get_authorization"))

    def test_read_only(self):
        catalog = [t for t in TOOL_CATALOG if t["name"] in ar.DESCRIPTIONS]
        self.assertEqual(len(catalog), 6)
        for t in catalog:
            self.assertTrue(t["readOnly"])
            name = t["name"]
            kw = {"action": "representative.register"} if name == "check_authorization" else {}
            if name.endswith("receipt"):
                kw["execution_id"] = self.eid
            result = self.call(name, **kw)
            self.assertEqual(result["authorization"], "UNKNOWN")
            self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(self.native.get_issue.call_count, 6)
        check = self.call("check_authorization", action="representative.register")
        self.assertEqual(check["blockers"], ["revocation_signal_needs_scope_check", "quota_exhausted"])
        self.assertEqual(check["current_attestation"], "absent")
        self.assertIn("exact_attestation_refs",check["unchecked"])
        self.assertTrue(check["requires_owner_recheck"])
        self.fetch.return_value["flags"]["purpose_unverified"] = True
        self.assertIn("purpose_or_limit_unverified",
                      self.call("check_authorization", action="representative.register")["blockers"])
        self.assertEqual(self.call("get_authorization_receipt", execution_id=str(uuid4()))["receipt"], "UNKNOWN")
        self.assertEqual(self.call("get_authorization_receipt", execution_id=self.eid)["receipt"]["status"], "registered")

    def test_authority_projection(self):
        old = self.call()
        self.assertEqual(old["sync_at"], "UNKNOWN")
        for key in ("authority", "logical_id", "source_revision", "source_id", "sync_at"):
            self.assertEqual(old[key], "UNKNOWN")
            self.assertEqual(old["items"][0][key], "UNKNOWN")
        for row in self.fetch.return_value["events"]:
            row.update(authority="multica", source_revision=None)
        self.assertEqual(self.call()["source_revision"], "UNKNOWN")
        for row in self.fetch.return_value["events"]:
            row.update(authority="guard_signed", logical_id="logical", source_id="source", source_revision=2)
        current = self.call("get_authorization")
        self.assertEqual(current["source_revision"], 2)
        self.assertEqual(current["baseline"]["authority"], "guard_signed")
        for row in self.fetch.return_value["events"]:
            row["authority"]="decision_service"
        self.assertEqual(self.call()["diagnostic"]["code"], "invalid_response")
        self.assertEqual(current["applicability"]["scope"], self.scope)
        self.assertNotEqual(current["as_of"], current["sync_at"])
        self.fetch.return_value["events"][0]["source_id"] = {"token": "secret"}
        self.assertEqual(self.call()["diagnostic"]["code"], "invalid_response")

    def test_no_implicit_inheritance(self):
        self.config.write_text(json.dumps([dict(self.grant, connector=[])]))
        self.assertIn("error", self.call())
        self.config.write_text("[]")
        self.assertIn("error", self.call())
        self.fetch.assert_not_called()

    def test_multiple_scopes(self):
        self.config.write_text(json.dumps([self.grant,dict(self.grant,scope="second")]))
        original = self.fetch.return_value
        def fetch(instance, scope, trace):
            return dict(original, events=[dict(row,scope=scope,event_id=scope+row["event_id"])
                                         for row in original["events"]])
        self.fetch.side_effect = fetch
        result = self.call("list_authorizations")
        self.assertEqual({e["scope"] for e in result["items"]}, {self.scope, "second"})
        self.assertEqual(len(result["scopes"]),2)
        self.assertEqual(self.call("get_authorization")["baseline"]["scope"], self.scope)

    def test_filter_page(self):
        first = self.call(limit=1)
        self.assertFalse(first["complete"])
        self.assertEqual(first["after"], "b")
        self.assertEqual(self.call(after="b")["items"][0]["event_id"], "a")
        self.assertEqual(self.call(status="expired")["items"], [])
        self.assertEqual(self.call(level="L2", status="active")["items"][0]["event_id"], "a")

    def test_scope_and_outage(self):
        self.assertIn("error", self.call(project_id=str(uuid4())))
        self.assertIn("error", self.call(issue_id=str(uuid4())))
        self.assertIn("error", self.g.call("other", "list_authorizations", self.card))
        self.assertIn("error", self.call(instance_id="alias"))
        self.fetch.assert_not_called()
        self.assertIn("items", self.call())
        self.native.get_issue.side_effect = MulticaAPIError("identity", "identity_mismatch")
        self.assertIn("error", self.call())
        self.fetch.assert_called_once()
        self.native.get_issue.side_effect = None
        self.fetch.return_value["events"][1]["project_id"] = str(uuid4())
        self.assertIn("error", self.call())
        self.fetch.side_effect = TimeoutError("secret")
        self.assertEqual(self.call()["diagnostic"]["code"], "timeout")

    def test_failure_categories_and_redaction(self):
        name = "list_authorization_policies"
        for exc, code, retryable in [
            (TimeoutError("secret"), "timeout", True),
            (ConnectionError("secret"), "upstream_unavailable", True),
            (ar.ResponseStatus(503), "upstream_unavailable", True),
            (ar.ResponseStatus(504), "timeout", True),
            (ar.ResponseStatus(502), "invalid_response", False),
            (ar.ResponseStatus(500), "internal_error", False),
            (PermissionError("secret"), "configuration_error", False),
            (RuntimeError("secret"), "internal_error", False),
        ]:
            self.fetch.side_effect = exc
            with self.assertLogs(ar.__name__, level="WARNING") as logs:
                result = self.call(name)
            self.assertFalse(result["ok"])
            self.assertEqual(result["authorization"], "UNKNOWN")
            self.assertNotIn("items", result)
            diag = result["diagnostic"]
            self.assertEqual((diag["code"],diag["retryable"]), (code,retryable))
            self.assertIn(diag["trace_id"], logs.output[0])
            self.assertNotIn("secret", str((logs.output,result)))
        self.fetch.side_effect = None
        self.fetch.return_value = {"events": [{"body": "secret"}]}
        self.assertEqual(self.call(name)["diagnostic"]["code"], "invalid_response")
        self.native.get_issue.side_effect = MulticaAPIError("issue","timeout")
        self.assertEqual(self.call(name)["diagnostic"]["stage"], "native")
        self.native.get_issue.side_effect = MulticaAPIError("issue","forbidden",http_status=403)
        self.assertEqual(self.call(name)["error"]["code"], "scope_unavailable")
        self.assertEqual(self.call(name, since="2027-02-01T00:00:00Z", until="2026-01-01T00:00:00Z")
                         ["error"]["code"],"invalid_arguments")

    def test_guard_http_status(self):
        with patch.object(ar.ssl, "SSLContext"), patch.object(ar, "HTTPSConnection") as client:
            response = client.return_value.getresponse.return_value.__enter__.return_value
            for status in (401,403,404):
                response.status = status
                with self.assertRaises(ar.Denied):
                    self.live_fetch(self.g.instances["tencent"], self.scope, "a"*32)
            response.status = 503
            with self.assertRaises(ar.ResponseStatus):
                self.live_fetch(self.g.instances["tencent"], self.scope, "a"*32)
            self.assertEqual(client.return_value.request.call_args.args[3]["X-Guard-Trace"], "a"*32)
            response.read.assert_not_called()
