import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import UUID


DEPLOYMENT = Path(__file__).resolve().parents[1] / "deployment" / "unblock"
WORKSPACE, PROJECT, ISSUE, THREAD, OTHER = (str(UUID(int=n)) for n in range(0xAA, 0xAF))
TOKEN = "ab" * 32
SHELL = "/usr/local/sbin/multica-wakeup-gate"


def load(name):
    spec = importlib.util.spec_from_file_location(name, DEPLOYMENT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def request(action="claim", workspace=WORKSPACE, issue=ISSUE):
    return f"wake-gate-v1 {action} {workspace} {PROJECT} {issue} {TOKEN}"


class WakeupSSHEntryTest(unittest.TestCase):
    def setUp(self):
        self.entry = load("gate-entry")
        mock_process = patch.object(self.entry.subprocess, "run")
        self.start = mock_process.start()
        self.addCleanup(mock_process.stop)

    def invoke(self, original, argv=None):
        output = io.BytesIO()
        stderr = io.StringIO()
        with (
            patch.dict(os.environ, {"SSH_ORIGINAL_COMMAND": original, "PYTHONPATH": "/untrusted"}, clear=True),
            patch.object(sys, "argv", [SHELL, "-c", SHELL] if argv is None else argv),
            patch.object(sys, "stdout", io.TextIOWrapper(output, write_through=True)),
            patch.object(sys, "stderr", stderr),
        ):
            code = self.entry.main()
            reply = output.getvalue()
        return code, reply, stderr.getvalue()

    def test_fixed_invocation_uses_clean_environment_and_stdin(self):
        self.start.return_value = subprocess.CompletedProcess([], 0, stdout=b"won\n")
        code, reply, stderr = self.invoke(request())
        self.assertEqual((code, reply, stderr), (0, b"won\n", ""))
        self.start.assert_called_once_with(
            ("/usr/bin/sudo", "-n", "-u", "multica-unblock", "--", "/usr/bin/python3", "-IB",
             "/opt/multica-unblock/pickup-current/gate-apply.py"),
            input=(request() + "\n").encode("ascii"), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"}, timeout=15, check=False,
        )

    def test_malformed_command_or_unexpected_shell_rejected(self):
        for original in ("id", request()+"\n", request()+" ;", request()+TOKEN, request().replace("claim", "grant"),
                         request().replace(TOKEN, TOKEN.upper()), request().replace(PROJECT, "bad"),
                         request().replace("wake-gate-v1 ", "wake-gate-v1\t")):
            with self.subTest(original=original):
                self.assertEqual(self.invoke(original)[:2], (64, b""))
        for argv in ([SHELL], [SHELL, "-c", "id"], ["/bin/sh", "-c", SHELL], [SHELL, "-c", SHELL, "extra"]):
            with self.subTest(argv=argv):
                self.assertEqual(self.invoke(request(), argv)[:2], (64, b""))
        self.start.assert_not_called()

    def test_only_valid_protocol_dispositions_can_escape(self):
        for rc, response in ((1, b"won\n"), (0, b"unexpected path\n"), (0, b"won\nextra\n")):
            self.start.return_value = subprocess.CompletedProcess([], rc, stdout=response)
            self.assertEqual(self.invoke(request()), (1, b"", "Wakeup gate unavailable\n"))
        self.start.side_effect = subprocess.TimeoutExpired([], 15)
        self.assertEqual(self.invoke(request()), (1, b"", "Wakeup gate unavailable\n"))


class WakeupGateApplyTest(unittest.TestCase):
    def setUp(self):
        self.module = load("gate-apply")
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        root = Path(temp_dir.name)
        self.module.SETTINGS = root / "pickup.json"
        self.module.CASES = root / "cases.json"
        self.module.DATABASE = root / "checkpoints.sqlite3"
        with sqlite3.connect(self.module.DATABASE) as db:
            db.execute("CREATE TABLE existing (id INT)")
        self.set_policy()

    def set_policy(self, *, mode="active", instance="tencent", workspace=WORKSPACE, old_issues=()):
        self.module.SETTINGS.write_text(
            json.dumps({"instance_id": instance, "workspace_id": workspace, "mode": mode}), encoding="utf-8"
        )
        self.module.CASES.write_text(json.dumps({
            "appointment_ssh_config": "/etc/multica-unblock/appointment-ssh.conf",
            "projects": [{
                "defaults": {"instance_id": "tencent", "workspace_id": WORKSPACE, "project_id": PROJECT},
                "cases": [{"issue_id": issue, "thread_id": THREAD} for issue in old_issues],
            }],
        }), encoding="utf-8")

    def invoke(self, original, argv=None):
        supplied = io.TextIOWrapper(io.BytesIO(original))
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            patch.object(sys, "argv", ["gate-apply.py"] if argv is None else argv),
            patch.object(sys, "stdin", supplied), patch.object(sys, "stdout", stdout),
            patch.object(sys, "stderr", stderr), patch.object(sys, "path", sys.path[:]),
        ):
            code = self.module.main()
        return code, stdout.getvalue(), stderr.getvalue()

    def send(self, action="claim", **scope):
        return self.invoke((request(action, **scope) + "\n").encode("ascii"))

    def test_active_claim_and_role_owned_reconciliation(self):
        self.assertEqual(self.send("status"), (0, "absent\n", ""))
        self.assertEqual(self.send(), (0, "won\n", ""))
        with sqlite3.connect(self.module.DATABASE) as db:
            self.assertEqual(db.execute("SELECT owner FROM unblock_wakeup_reservations").fetchall(), [("cloud",)])
        self.set_policy(mode="drain")
        self.assertEqual(self.send("status"), (0, "pending\n", ""))
        self.assertEqual(self.send("complete"), (0, "done\n", ""))
        self.assertEqual(self.send("status"), (0, "done\n", ""))

    def test_stopped_mismatched_workspace_or_legacy_claim_busy(self):
        for policy in ({"mode": "drain"}, {"mode": "observe"}, {"instance": "test"},
                       {"workspace": OTHER}, {"old_issues": [ISSUE]}, {"old_issues": [ISSUE.upper()]}):
            with self.subTest(policy=policy):
                self.set_policy(**policy)
                self.assertEqual(self.send(), (0, "busy\n", ""))
                self.assertEqual(self.send("status"), (0, "absent\n", ""))

    def test_abort_releases_pending_claim_and_bad_inputs_are_rejected(self):
        valid = (request()+"\n").encode("ascii")
        for original in (valid[:-1], valid+b"extra", valid+b"\n", valid.replace(b"claim", b"delete"), b""):
            with self.subTest(original=original):
                self.assertEqual(self.invoke(original)[:2], (64, ""))
        self.assertEqual(self.invoke(valid, ["gate-apply.py", "override"])[:2], (64, ""))
        self.assertEqual(self.send(), (0, "won\n", ""))
        self.assertEqual(self.send("abort"), (0, "released\n", ""))
        self.assertEqual(self.send("status"), (0, "absent\n", ""))

    def test_broken_config_disallows_claim_and_hides_error(self):
        self.module.SETTINGS.write_text('{"mode": "active", "mode": "drain"}', encoding="utf-8")
        self.assertEqual(self.send(), (1, "", "Wakeup gate unavailable\n"))
        self.set_policy()
        self.module.CASES.write_text('{"projects": "broken"}', encoding="utf-8")
        self.assertEqual(self.send(), (1, "", "Wakeup gate unavailable\n"))
