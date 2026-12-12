from array import array
from hashlib import sha256
from io import BytesIO
import sys
import unittest
import wave

from pause_repair import repair_pcm16


RATE = 8000
STEP = RATE // 100


def encode(samples, rate=RATE, channels=1):
    pcm = array("h", samples)
    if sys.byteorder == "big":
        pcm.byteswap()
    with BytesIO() as buf:
        with wave.open(buf, "wb") as handle:
            handle.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
            handle.writeframes(pcm.tobytes())
        return buf.getvalue()


def decode(data):
    with wave.open(BytesIO(data), "rb") as handle:
        return handle.readframes(handle.getnframes())


class PauseRepair(unittest.TestCase):
    def test_repair_keeps_every_retained_sample_and_outputs_stable_cuts(self):
        first = [150, -300] * (STEP * 7)
        weak_lead = [12, -5] * STEP
        silence = [0, -3, 2, 0] * (STEP * 60 // 4)
        weak_tail = [9, 5] * (STEP * 2)
        short = [0] * (20 * STEP)
        samples = first + weak_lead + silence + weak_tail + first + short + first
        gap = (len(first), len(first + weak_lead + silence + weak_tail))
        short_gap = (len(samples) - len(first + short), len(samples) - len(first))
        source = encode(samples)
        expected = sha256(source).hexdigest()
        args = dict(expected_sha256=expected, effective_frames=len(samples), gaps=[gap, short_gap],
                    target_frames=len(samples) - 30 * STEP, max_frames=len(samples) - 29 * STEP)
        derived, receipt = repair_pcm16(source, **args)
        self.assertEqual((derived, receipt), repair_pcm16(source, **args))
        self.assertEqual(receipt["source_sha256"], expected)
        self.assertEqual(receipt["candidate_sha256"], sha256(derived).hexdigest())
        self.assertEqual(receipt["removed_frames"], 30 * STEP)
        self.assertEqual(receipt["candidate_effective_frames"], args["target_frames"])
        cut, = receipt["cuts"]
        start, end = cut["start_frame"], cut["end_frame_exclusive"]
        self.assertGreaterEqual(start - len(first + weak_lead), 3 * STEP)
        self.assertGreaterEqual(len(first + weak_lead + silence) - end, 3 * STEP)
        self.assertEqual(cut["join_frame"], start)
        self.assertEqual(samples[start - 1], 0)
        self.assertEqual(samples[end], 0)
        self.assertLessEqual(max(abs(value) for value in samples[start:end]), 3)
        self.assertGreaterEqual(cut["retained_gap_frames"], 20 * STEP)
        self.assertEqual(decode(derived), decode(encode(samples[:start] + samples[end:])))

    def test_measured_gap_may_contain_weak_speech_or_no_zero_join(self):
        front_and_back = [240] * (4 * STEP)
        for low_value in (1, 4):
            with self.subTest(low_value=low_value):
                samples = front_and_back + [low_value] * (65 * STEP) + front_and_back
                source = encode(samples)
                self.assertIsNone(repair_pcm16(
                    source, expected_sha256=sha256(source).hexdigest(), effective_frames=len(samples),
                    gaps=[(4 * STEP, 69 * STEP)], target_frames=19 * STEP, max_frames=40 * STEP,
                ))

    def test_sparse_zero_join_can_reach_maximum_with_a_larger_cut(self):
        frames = 100 * STEP
        samples = [999] * (10 * STEP) + [1] * (80 * STEP) + [999] * (10 * STEP)
        start = 20 * STEP
        samples[start - 1] = samples[start + 40 * STEP] = 0
        data = encode(samples)
        result = repair_pcm16(
            data, expected_sha256=sha256(data).hexdigest(), effective_frames=frames,
            gaps=[(10 * STEP, 90 * STEP)], target_frames=70 * STEP, max_frames=74 * STEP,
        )
        self.assertEqual(result[1]["removed_frames"], 40 * STEP)

    def test_inadequate_safe_capacity_produces_no_candidate(self):
        samples = [500] * (10 * STEP) + [0] * (40 * STEP) + [500] * (10 * STEP)
        data = encode(samples)
        self.assertIsNone(repair_pcm16(
            data, expected_sha256=sha256(data).hexdigest(), effective_frames=len(samples),
            gaps=[(10 * STEP, 50 * STEP)], target_frames=28 * STEP, max_frames=29 * STEP,
        ))

    def test_reject_malformed_identity_format_and_span(self):
        samples = [500] * (70 * STEP)
        data = encode(samples)
        base = dict(expected_sha256=sha256(data).hexdigest(), effective_frames=len(samples),
                    target_frames=27 * STEP, max_frames=34 * STEP, gaps=[])
        for override in (
            dict(expected_sha256="wrong"), dict(max_frames=True), dict(target_frames=0),
            dict(effective_frames=len(samples) + 1), dict(gaps=[(0, 70)]),
            dict(gaps=[(700, 900), (800, 1500)]), dict(gaps=[(12, len(samples))]),
            dict(gaps=[(1, 1000)], effective_frames=5),
            dict(gaps=[(22, False)]),
        ):
            with self.subTest(override=override), self.assertRaises(ValueError):
                repair_pcm16(data, **{**base, **override})
        for malformed in (data[:22], data[:-1], encode(samples, channels=2), encode(samples, rate=22050)):
            with self.subTest(malformed_len=len(malformed)), self.assertRaises(ValueError):
                repair_pcm16(malformed, **{**base, "expected_sha256": sha256(malformed).hexdigest()})
