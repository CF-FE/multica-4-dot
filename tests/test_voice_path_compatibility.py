"""Offline C2 boundary probes. No synthesis or real approvals."""
import io
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import patch
import wave


class VoiceCompatibility(TestCase):
    def setUp(self):
        # Include lazy imports from the production adapter for the full test.
        audio = Path(__file__).resolve().parents[1] / "deployment/fanren-audio"
        self.enterContext(patch.object(sys, "path", [str(audio), *sys.path]))
        import test_first_episode as fixture
        self.fixture = fixture
        f = self.f = fixture.FirstEpisodeTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.ref = f.spec["contracts"]["甲"]
        self.original = fixture.fe.load((f.inputs / self.ref["file"]).read_bytes())

    def changed(self, *, audio=None, **changes):
        # Re-pin synthetic bytes so a stale digest cannot mask the actual check.
        f = self.f
        contract = dict(self.original, **changes)
        if audio is not None:
            contract["reference"] = f.put("changed.wav", audio)
        self.ref.update(f.put(self.ref["file"], contract))
        registry = self.fixture.fe.load((f.inputs / "registry.json").read_bytes())
        registry["references"][contract["registry_id"]].update(
            contract_sha256=self.ref["sha256"], reference_sha256=contract["reference"]["sha256"])
        f.spec["registry"] = f.put("registry.json", registry)
        return f.materialize(1).binding

    def test_mixed_episode_and_unmatched_registry(self):
        self.assertEqual(self.changed()["character_id"], "C1")
        for field, value, reason in (
            ("model", "Qwen/Qwen3-TTS-12Hz-1.7B-Base", "unverified role"),
            ("model_revision", "other", "unverified role"),
            ("model_manifest_sha256", "b"*64, "unverified role"),
            ("speaker", "乙", "unverified role"),
            ("approval_id", self.fixture.uid(99), "unbound registry"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, reason):
                self.changed(**{field: value})

    def test_scope_changes_do_not_create_new_first_take(self):
        f = self.f
        first = self.changed()
        quota = self.fixture.fc.first_quota
        quota.reserve(f.folder, first, quota.PRODUCE, 180, f.spec["limits"])
        # The fixture reference has 120 mono frames at 24 kHz.
        for frames, rate in ((121, 24000), (120, 16000), (0, 24000)):
            out = io.BytesIO()
            with wave.open(out, "wb") as wav:
                wav.setparams((1, 2, rate, 0, "NONE", "NONE"))
                wav.writeframes(bytes(frames*2))
            if not frames:
                with self.assertRaisesRegex(ValueError, "invalid reference audio"):
                    self.changed(audio=out.getvalue())
                continue
            self.assert_changed_scope(first, self.changed(audio=out.getvalue()))
        for change in (dict(spoken_text="另一句"), dict(generation=dict(max_new_tokens=512)), dict(seed=9)):
            with self.subTest(change=change):
                self.assert_changed_scope(first, self.changed(**change))

    def assert_changed_scope(self, first, other):
        self.assertNotEqual(first["scope_id"], other["scope_id"])
        self.assertEqual(first["registration_id"], other["registration_id"])
        quota = self.fixture.fc.first_quota
        with self.assertRaisesRegex(ValueError, "already charged"):
            quota.preview(self.f.folder, other, quota.PRODUCE, 180, self.f.spec["limits"])

    def test_one_ledger_counts_both_roles_regardless_of_model_label(self):
        # Exercise the debit boundary alone. A model label cannot enable recording.
        f = self.f
        quota = self.fixture.fc.first_quota
        first = f.materialize(1).binding
        second = dict(f.materialize(2).binding, model="Base")
        limits = dict(f.spec["limits"], calls=1)
        quota.reserve(f.folder, first, quota.PRODUCE, 180, limits)
        with self.assertRaisesRegex(ValueError, "quota exhausted"):
            quota.preview(f.folder, second, quota.PRODUCE, 180, limits)
