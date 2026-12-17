"""Disposable native approval and continuation fixtures, never a live Run."""
from base64 import b64encode
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import test_native_sources as fixture
from test_native_sources import cli, sql, uid


@unittest.skipUnless(os.getenv("GUARD_SYNTHETIC") == "1", "synthetic database only")
class Business(unittest.TestCase):
    call = fixture.Enrollment.call
    review = fixture.Enrollment.review

    def setUp(self):
        fixture.Enrollment.setUp(self)
        for mock in (patch.dict(os.environ, MULTICA_AGENT_ID=self.agent),
                     patch.object(cli.client, "native_identity", return_value=(self.task, self.token)),
                     patch.object(cli.client, "request", side_effect=self.transport)):
            mock.start()
            self.addCleanup(mock.stop)

    def transport(self, token, request):
        self.assertEqual(token, self.token)
        return self.call(request)

    def test_sample_adoption(self):
        subject = dict(resource="sample-B", version="v1", operation_id="intent")
        action = "sample.adopt"
        execution = cli.client.operation(action, subject, self.proj)
        nonce = fixture.digest(uid())
        challenges = []
        effects = []

        def process(cmd, **kw):
            if cmd[0] != "/usr/bin/openssl":
                return fixture.reader(cmd, **kw)
            self.assertEqual(cmd[1:4], ["dgst", "-sha256", "-sign"])
            self.assertEqual(kw["input"], f"guard.dispatch/v1\n{nonce}\n{self.task}\n{execution}".encode())
            challenges.append(execution)
            return subprocess.CompletedProcess(cmd, 0, stdout=b"fixture-signature")

        def effect(signature, task):
            self.assertEqual(signature, b64encode(b"fixture-signature").decode())
            self.assertEqual(task, self.task)
            effects.append(execution)

        with TemporaryDirectory() as folder, patch.object(subprocess, "run", side_effect=process):
            manifest = Path(folder) / "operations.json"
            manifest.write_text(json.dumps([subject]))
            args = ["auto", "isolated", "--action", action, "--subjects", str(manifest)]
            terms = [self.peer, "1", self.payload["valid_from"], self.payload["valid_until"]]
            body = cli.run(["question", *args, "--terms", *terms, "--option-b"])
            sql(f"UPDATE comment SET content=$q${body}$q$ WHERE id='{self.qid}';"
                f"UPDATE comment SET content='采用 B。' WHERE id='{self.aid}'")
            binding = cli.run(["bind", *args])
            self.assertEqual(binding["status"], "bound", binding)
            with self.assertRaises(PermissionError):
                cli.client.run_delegated(action, subject, nonce, effect)
            self.review(binding["review_digest"])
            with self.assertRaises(PermissionError):
                cli.client.run_delegated(action, subject, "", effect)
            with self.assertRaises(PermissionError):
                cli.client.run_protected(action, subject, effect)
            cli.client.run_delegated(action, subject, nonce, effect)
            with self.assertRaises(PermissionError):
                cli.client.run_delegated(action, subject, fixture.digest(uid()), effect)
            self.assertEqual(challenges, [execution])
            self.assertEqual(effects, [execution])
            receipt = cli.run(["receipt", *args, "--intent", execution])
            self.assertEqual(receipt["status"], "writer_returned")
            self.assertEqual(receipt["remaining"], 0)

    def test_cover_continuation(self):
        sys.path.insert(0, str(ROOT.parent / "deployment/fanren-cover"))
        self.addCleanup(sys.path.pop, 0)
        import cover_cycle as cover

        host = object.__new__(cover.Host)
        host.agent, host.run, host.issue, host.source = self.agent, self.task, self.card, uid()
        host.policy = dict(lead=self.agent, workspace=self.ws, project=self.proj, designer=uid(), entry="cover-cycle")
        dispatch = uid()
        data = dict(parent=None, run=self.task, plan=dict(brief=uid(), limit=1, method="layout"),
                    context=dict(unit="fixture", verification=uid(), asset=uid(), source=host.source,
                                 next_version="fixture-v2"))
        slot = dict(dispatch=dispatch, data=data, round=1, state="posted", delivery=None, returned=None)
        host.slots = {host.source: slot}
        text = cover.dispatch_text(host.policy, data, 1)
        sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,source_task_id,content,created_at,updated_at)
          VALUES ('{dispatch}','{self.ws}','{self.card}','agent','{self.agent}','{self.task}',$d${text}$d$,
                  now()-interval '3 minutes',now()-interval '3 minutes');
          UPDATE comment SET content='是否继续核对本次封面交接回执？',parent_id='{dispatch}' WHERE id='{self.qid}';""")

        def reload_thread():
            rows = json.loads(sql(f"SELECT json_agg(c) FROM comment c WHERE issue_id='{self.card}'"))
            host.thread = SimpleNamespace(comments={r["id"]:r for r in rows},
                                          in_scope=lambda r: r["issue_id"] == self.card and r["workspace_id"] == self.ws)

        with patch.object(cover, "continuation_reply", side_effect=lambda aid: cli.reply_client.classify("continuation", aid)):
            for answer, expected in (("继续。", "receipt_checked"), ("可以，但先不要执行", "paused"),
                                     ("不同意", "declined"), ("只批准一次", "scope_review")):
                sql(f"UPDATE comment SET content='{answer}' WHERE id='{self.aid}'")
                reload_thread()
                result = host.inspect_continuation(self.aid)
                self.assertEqual(result["status"], expected)
                self.assertEqual("ledger_state" in result, expected == "receipt_checked")
                self.assertFalse(result["execution_authorized"])
            sql(f"UPDATE member SET role='member' WHERE user_id='{self.owner}'")
            with self.assertRaises(ValueError):
                host.inspect_continuation(self.aid)
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.origin WHERE issue_id='{self.card}'"), "0")


if __name__ == "__main__":
    unittest.main()
