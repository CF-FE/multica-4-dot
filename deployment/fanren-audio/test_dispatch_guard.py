from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import install_guard


class MacTicketCallbackTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.production = self.root / "production"
        self.production.mkdir()
        self.pointer = self.production / "active"
        self.select(install_guard.OLD)
        (self.production / ".lock").touch()
        (self.root / "cycle/locks").mkdir(mode=0o700, parents=True)
        upstream = Path(__file__).resolve().parents[3] / "fanren-work/scripts/audio_speed_slots.py"
        sources = (upstream, install_guard.ROOT / install_guard.BACKUP, install_guard.ROOT / install_guard.REL)
        for source in sources:
            if source.is_file() and sha256(source.read_bytes()).hexdigest() == install_guard.BASE:
                original = source.read_bytes()
                break
        else:
            self.skipTest("matching frozen Mac speed slot fixture is unavailable")
        self.callback = self.root / install_guard.REL
        self.callback.parent.mkdir()
        self.callback.write_bytes(original)
        self.callback.chmod(0o600)
        with patch.object(install_guard, "busy", return_value=False):
            result = install_guard.deploy(self.root, "install")
        self.assertEqual(result["callback"], sha256(self.callback.read_bytes()).hexdigest())
        self.assertEqual(install_guard.deploy(self.root, "verify"), result)
        self.new_release = "4" * 64
        self.policy = self.root / "revision-test-policy"
        self.policy.write_bytes(b"pace settings")
        self.policy_sha = sha256(self.policy.read_bytes()).hexdigest()
        self.guard = self.production / self.new_release / "fanren-audio/dispatch_guard.py"
        self.guard.parent.mkdir(parents=True)
        original_guard = Path(__file__).with_name("dispatch_guard.py").read_text()
        policy_line = next(line for line in original_guard.splitlines() if line.startswith("POLICY = "))
        self.guard.write_text(original_guard.replace(policy_line, f"POLICY = Path({str(self.policy)!r})"))
        bindings = self.guard.with_name("role_scopes.json")
        bindings.write_bytes(Path(__file__).with_name("role_scopes.json").read_bytes())
        bindings.chmod(0o600)
        self.authorized = runpy.run_path(str(self.guard))["authorized"]
        self.coords = {name: str(uuid4()) for name in ("workspace_id", "project_id", "issue_id", "registration_id")}
        self.coords.update(target_revision=2, slot_id="T005_000_046")
        self.expected = dict(self.coords, run_id=str(uuid4()), comment_id=str(uuid4()))
        self.ticket = dict(self.coords, registration_revision=2, grant_id=str(uuid4()), ticket_kind="managed_speed_renewal",
                           slot_ids=[self.coords["slot_id"]], indexes=[0], scope={"max_generation_per_segment": 1,
                           "segments": ["line"], "voice_reference": "voice"}, adjustments={"0": "deliver"})
        self.events = []
        self.select(self.new_release)

    def select(self, release):
        self.pointer.write_text(release + "\n")
        self.pointer.chmod(0o600)

    def authorize_original(self, expected, ticket):
        self.events.append("authorize original")
        now = datetime.now(timezone.utc)
        return dict(window=dict(run_id=expected["run_id"], status="open", window_id=str(uuid4()),
                                not_before=(now - timedelta(seconds=1)).isoformat(),
                                expires_at=(now + timedelta(minutes=1)).isoformat()))

    def answer(self, *, expected=None, authority=None, ticket=None):
        module = runpy.run_path(str(self.callback))
        call = module["answer_ticket"]
        expected = self.expected if expected is None else expected
        ticket = self.ticket if ticket is None else ticket
        call.__globals__["read_ticket"] = lambda *_: ticket
        query = module["request_ticket"](expected)
        return call(query, expected, authority or self.authorize_original, "/trusted/run")

    def lease(self):
        return self.authorized(self.root, self.coords, self.expected["run_id"], self.expected["comment_id"],
                               self.policy_sha)

    def test_all_prepared_slots_rejected_with_even_a_live_proof(self):
        import json
        verify = runpy.run_path(str(self.guard))["verify"]
        protected = json.loads(self.guard.with_name("role_scopes.json").read_bytes())
        count = 0
        for issue, profile in protected["episodes"].items():
            for group in profile["groups"].values():
                for slot in [*group["targets"], group["representative"]]:
                    self.coords.update(issue_id=issue, slot_id=slot)
                    self.expected.update(self.coords)
                    with self.lease(), self.assertRaises(ValueError):
                        verify(self.root, self.expected)
                    count += 1
        self.assertEqual(count, 19)

    def test_two_managed_kinds_need_owner_context(self):
        for kind in ("managed_speed_renewal", "managed_private_retake"):
            with self.subTest(kind=kind):
                ticket = dict(self.ticket, ticket_kind=kind)
                with self.assertRaisesRegex(ValueError, "original audio-cycle resume"):
                    self.answer(ticket=ticket)
                with self.lease():
                    self.assertEqual(self.answer(ticket=ticket)["ticket"], ticket)
                with self.assertRaisesRegex(ValueError, "original audio-cycle resume"):
                    self.answer(ticket=ticket)

    def test_exact_binding_and_original_authority(self):
        with self.lease():
            for key in ("workspace_id", "project_id", "issue_id", "registration_id", "target_revision", "slot_id",
                        "run_id", "comment_id"):
                expected, original_ticket = self.expected.copy(), self.ticket.copy()
                bad = 3 if key == "target_revision" else "T005_000_045" if key == "slot_id" else str(uuid4())
                expected[key] = bad
                if key in self.coords:
                    original_ticket[key] = bad
                original_ticket.update(registration_revision=3, slot_ids=[expected["slot_id"]])
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "original audio-cycle resume"):
                    self.answer(expected=expected, ticket=original_ticket)
            with self.assertRaisesRegex(ValueError, "original ticket"):
                self.answer(ticket=dict(self.ticket, indexes=[]))
            def reject(*_):
                raise ValueError("original permission revoked")
            with self.assertRaisesRegex(ValueError, "original permission revoked"):
                self.answer(authority=reject)

    def test_policy_change_and_cutover_invalidate_proof(self):
        with self.lease():
            self.policy.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "original audio-cycle resume"):
                self.answer()
            self.policy.write_bytes(b"pace settings")
            self.select("f" * 64)
            with self.assertRaisesRegex(ValueError, "original audio-cycle resume"):
                self.answer()

    def test_process_exit_invalidates_even_if_proof_survives(self):
        code = (
            "import os,runpy,sys; from pathlib import Path; "
            + f"authorize=runpy.run_path({str(self.guard)!r})['authorized']; "
            + f"lease=authorize(Path({str(self.root)!r}),{self.coords!r},{self.expected['run_id']!r},"
            + f"{self.expected['comment_id']!r},{self.policy_sha!r}); "
            + "lease.__enter__(); print('ready',flush=True); sys.stdin.readline(); os._exit(0)"
        )
        with subprocess.Popen([sys.executable, "-B", "-c", code], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True) as child:
            try:
                self.assertEqual(child.stdout.readline().strip(), "ready")
                self.answer()
            finally:
                child.stdin.write("\n")
                child.stdin.flush()
                child.wait(timeout=4)
        self.assertEqual(len(list((self.root / "cycle/locks").glob("*/proof.json"))), 1)
        with self.assertRaisesRegex(ValueError, "original audio-cycle resume"):
            self.answer()
        with self.lease():
            self.answer()

    def test_adjacent_rollback_unrelated_ticket_and_installer_in_flight(self):
        self.answer(ticket=dict(self.ticket, ticket_kind="native_whole_retake"))
        with self.assertRaisesRegex(ValueError, "select prior"):
            install_guard.deploy(self.root, "rollback")
        self.select(install_guard.OLD)
        self.answer()
        content = self.callback.read_bytes()
        with patch.object(install_guard, "busy", return_value=True):
            with self.assertRaisesRegex(ValueError, "active production"):
                install_guard.deploy(self.root, "rollback")
        self.assertEqual(self.callback.read_bytes(), content)
        with patch.object(install_guard, "busy", return_value=False):
            result = install_guard.deploy(self.root, "rollback")
        self.assertFalse(result["guarded"])
        self.assertEqual(result["callback"], install_guard.BASE)
        self.answer()
