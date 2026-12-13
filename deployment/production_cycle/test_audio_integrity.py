from hashlib import sha256
from pathlib import Path
import struct
import tempfile
import unittest
import wave

from audio_integrity import check_audio


RATE = 1000
VOICE = [1400, -1400] * (RATE // 2)
SILENCE = [0] * (RATE // 10)
CLEAN = VOICE + SILENCE


class AudioIntegrityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "artifact.wav"

    def write(self, samples, channels=1):
        with wave.open(str(self.path), "wb") as output:
            output.setparams((channels, 2, RATE, 0, "NONE", "not compressed"))
            output.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        return sha256(self.path.read_bytes()).hexdigest()

    def test_complete_evidence_allows_speed_edit_without_changing_wav(self):
        digest = self.write(CLEAN)
        content = {"artifact_sha256": digest, "words": "verified", "tail": "verified",
                   "text_sha256": "verified text digest"}
        report = check_audio(self.path, expected_sha256=digest, generation={"terminal_reason": "eos"},
                             content=content, expected_text_sha256="verified text digest")
        self.assertEqual(report["status"], "verified")
        self.assertTrue(report["allow_speed_edit"])
        self.assertTrue(report["integrity_pass"])
        self.assertEqual(sha256(self.path.read_bytes()).hexdigest(), digest)

    def test_asr_can_never_make_content_verified_or_defective(self):
        digest = self.write(CLEAN)
        for asr in ("perfect match", "possible trailing divergence"):
            with self.subTest(asr=asr):
                report = check_audio(self.path, generation={"terminal_reason": "eos"},
                                     content={"artifact_sha256": digest, "asr": asr})
                self.assertEqual(report["status"], "awaiting_evidence")
                self.assertEqual((report["content"]["words"], report["content"]["tail"]),
                                 ("pending", "pending"))
                self.assertFalse(report["allow_speed_edit"])

    def test_words_tail_and_script_are_independent_bindings(self):
        digest = self.write(CLEAN)
        generation = {"terminal_reason": "eos"}
        for words, tail, expected in (("verified", "pending", "awaiting_evidence"),
                                      ("pending", "verified", "awaiting_evidence"),
                                      ("defect", "verified", "content_defect"),
                                      ("verified", "defect", "content_defect")):
            with self.subTest(words=words, tail=tail):
                evidence = {"artifact_sha256": digest, "words": words, "tail": tail}
                result = check_audio(self.path, generation=generation, content=evidence)
                self.assertEqual(result["status"], expected)
                self.assertFalse(result["allow_speed_edit"])
        for stale, script in (("stale artifact", None), (digest, "stale script")):
            result = check_audio(self.path, generation=generation, expected_text_sha256=script,
                                 content={"artifact_sha256": stale, "words": "verified", "tail": "verified"})
            self.assertEqual(result["content"]["binding"], "unverified")
            self.assertEqual(result["status"], "awaiting_evidence")

    def test_each_acoustic_risk_blocks_edit_despite_content_proof(self):
        examples = {
            "dc_offset": [sample + 1000 for sample in CLEAN],
            "no_clear_signal": SILENCE,
            "long_silent_tail": VOICE + SILENCE * 16,
            "long_low_energy": VOICE + SILENCE * 32 + CLEAN,
            "active_tail": VOICE,
        }
        for risk, samples in examples.items():
            with self.subTest(risk=risk):
                digest = self.write(samples)
                report = check_audio(self.path, generation={"terminal_reason": "eos"},
                                     content={"artifact_sha256": digest, "words": "verified", "tail": "verified"})
                self.assertEqual(report["status"], "technical_hold")
                self.assertIn(risk, report["audio"]["risks"])
                self.assertFalse(report["allow_speed_edit"])
                self.assertEqual(report["content"]["tail"], "verified")

    def test_stereo_cannot_cancel_offset_or_live_tail(self):
        stereo = [value for sample in VOICE for value in (sample + 800, -sample - 800)]
        self.write(stereo, channels=2)
        report = check_audio(self.path)
        self.assertEqual(len(report["audio"]["channel_metrics"]), 2)
        self.assertIn("dc_offset", report["audio"]["risks"])
        self.assertIn("active_tail", report["audio"]["risks"])

    def test_cap_inference_distinct_from_explicit_stop_and_count(self):
        self.write(CLEAN)
        geometry = {"max_new_tokens": 12, "samples_per_frame": 100, "sample_rate_hz": RATE}
        for info, cap, termination in (
            ({}, "inferred_from_pcm_length", "not_reported"),
            ({"terminal_reason": "eos"}, "inferred_from_pcm_length", "reported_end"),
            ({"terminal_reason": "length"}, "reported_limit", "reported_limit"),
            ({"generated_tokens": 12}, "token_count_at_limit", "not_reported"),
        ):
            with self.subTest(info=info):
                report = check_audio(self.path, generation={**geometry, **info})
                self.assertEqual(report["status"], "technical_hold")
                self.assertEqual(report["generation"]["cap_status"], cap)
                self.assertEqual(report["generation"]["termination"], termination)
                self.assertEqual(report["content"]["words"], "pending")

    def test_below_cap_never_fabricates_termination_or_words(self):
        self.write(CLEAN)
        report = check_audio(self.path, generation={"max_new_tokens": 24, "samples_per_frame": 100})
        self.assertEqual(report["generation"]["cap_status"], "below_limit")
        self.assertIsNone(report["generation"]["terminal_reason"])
        self.assertEqual(report["status"], "awaiting_evidence")

    def test_unavailable_and_bad_generation_evidence_cannot_pass(self):
        digest = self.write(CLEAN)
        evidence = {"artifact_sha256": digest, "words": "verified", "tail": "verified"}
        for generation, risk in (
            ({"terminal_reason": "timeout"}, "generation_interrupted"),
            ({"max_new_tokens": True}, "invalid_generation_evidence"),
            ({"sample_rate_hz": 24000, "terminal_reason": "eos"}, "generation_sample_rate_mismatch"),
        ):
            with self.subTest(generation=generation):
                report = check_audio(self.path, generation=generation, content=evidence)
                self.assertIn(risk, report["generation"]["risks"])
                self.assertFalse(report["integrity_pass"])
        result = check_audio(self.path, content=evidence)
        self.assertEqual(result["status"], "awaiting_evidence")

    def test_digest_and_wav_structure_fail_closed(self):
        self.write(CLEAN)
        report = check_audio(self.path, expected_sha256="different")
        self.assertIn("artifact_digest_mismatch", report["audio"]["risks"])
        self.path.write_bytes(self.path.read_bytes()[:-9])
        report = check_audio(self.path)
        self.assertIn("incomplete_pcm", report["audio"]["risks"])
        self.path.write_bytes(b"invalid")
        report = check_audio(self.path)
        self.assertIn("invalid_wav", report["audio"]["risks"])
        self.assertEqual(report["status"], "technical_hold")


if __name__ == "__main__":
    unittest.main()
