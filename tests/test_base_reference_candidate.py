"""Q3 offline contract check. Synthetic fixtures only, no production entry point.

The caller supplies an independent trusted snapshot. Authentication, rights,
registry lookup, device checks and issuance remain outside this experiment.
"""
from copy import deepcopy
from hashlib import sha256
import json
import struct
import unittest


SAMPLE_KEYS = ("temperature", "top_p", "top_k", "subtalker_temperature",
               "subtalker_top_p", "subtalker_top_k")


def digest(data):
    return sha256(data).hexdigest()


def require(ok, field):
    if not ok:
        raise ValueError(field)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate field")
    return result


def verify(approved, *, episode, role, turn, purpose, contract, wav):
    """Check one binding. Only effective values recorded in the input count."""
    require(approved["approved"] is True and purpose == approved["purpose"] == "internal_episode"
            and approved["episode"] == episode
            and turn in approved["turns"] and role == approved["role"], "scope")
    doc = json.loads(contract.decode("utf-8"), object_pairs_hook=unique)
    voice = doc["selected_voice"]
    require(doc["canonical_id"] == role and voice["model"] == approved["model"]
            and voice["mode"] == "base_fixed_reference"
            and voice["revision"] == approved["revision"], "identity")
    ref = voice["reference"]
    text = ref["text"]
    require(isinstance(text, str) and text.strip()
            and text == voice["clone_prompt_creation"]["ref_text"]
            and digest(text.encode("utf-8")) == approved["text_sha"], "text")
    replay = doc["replay_evidence"]
    seed = replay["seed_setting"]["question"]
    require(type(seed) is int and seed == approved["seed"], "seed")
    call = voice["generation_call"]
    require(type(call) is dict, "generation_call")
    for key in SAMPLE_KEYS:
        actual = call[key] if key in call else replay["effective_generation_defaults_merged"][key]
        kinds = (int,) if key.endswith("top_k") else (float, int)
        require(type(actual) in kinds and actual == approved["sampling"][key], key)

    # This candidate supports only canonical 44-byte mono PCM16 headers.
    frames, rate = approved["frames"], approved["rate"]
    require(type(frames) is int and frames > 0 and rate == 24000, "reference requirements")
    size = frames * 2
    header = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + size, b"WAVE", b"fmt ",
                         16, 1, 1, rate, rate * 2, 2, 16, b"data", size)
    require(len(wav) == size + 44 and wav[:44] == header, "PCM format or frames")
    require(digest(wav) == ref["sha256"] == approved["wav_sha"], "reference digest")
    require(digest(contract) == approved["contract_sha"], "contract digest")


class BaseReferenceCandidate(unittest.TestCase):
    def setUp(self):
        self.wav = self.audio()
        text = "仅用于测试。"
        sampling = dict(zip(SAMPLE_KEYS, (0.6, 0.85, 30, 0.7, 0.95, 36)))
        # Both the approved snapshot and the submitted bytes are independent
        # of subsequent edits. No approved field is sourced from a new submission.
        self.approved = dict(approved=True, purpose="internal_episode", episode="synthetic-v2",
                             role="X", turns=("P002", "P004"),
                             model="fixture-base", revision="r1", frames=120, rate=24000,
                             text_sha=digest(text.encode()), wav_sha=digest(self.wav),
                             sampling=sampling, seed=42)
        self.voice = dict(model="fixture-base", revision="r1", mode="base_fixed_reference",
                          reference=dict(text=text, sha256=digest(self.wav)),
                          clone_prompt_creation=dict(ref_text=text), generation_call=dict(top_k=30))
        self.replay = dict(seed_setting=dict(question=42),
                           effective_generation_defaults_merged=deepcopy(sampling))
        self.doc = dict(canonical_id="X", selected_voice=self.voice, replay_evidence=self.replay)
        self.approved["contract_sha"] = digest(self.encoded())

    @staticmethod
    def audio(frames=120, rate=24000):
        import io
        import wave
        out = io.BytesIO()
        with wave.open(out, "wb") as writer:
            writer.setparams((1, 2, rate, 0, "NONE", "NONE"))
            writer.writeframes(bytes(frames * 2))
        return out.getvalue()

    def encoded(self):
        return json.dumps(self.doc).encode()

    def check(self, **changes):
        args = dict(episode="synthetic-v2", role="X", turn="P002", purpose="internal_episode",
                    contract=self.encoded(), wav=self.wav)
        verify(self.approved, **dict(args, **changes))

    def test_scope(self):
        self.check()
        self.check(turn="P004")
        for change in (dict(turn="P003"), dict(role="Y"), dict(episode="synthetic-v3")):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "scope"):
                self.check(**change)
        self.approved["approved"] = False
        with self.assertRaisesRegex(ValueError, "scope"):
            self.check()

    def test_purpose_is_an_independent_constraint(self):
        with self.assertRaisesRegex(ValueError, "scope"):
            self.check(purpose="publish")
        self.approved["purpose"] = "archive-only"
        with self.assertRaisesRegex(ValueError, "scope"):
            self.check()
        with self.assertRaisesRegex(ValueError, "scope"):
            self.check(purpose="archive-only")

    def test_rehashed_audio_drift(self):
        for data, error in ((self.audio(121), "frames"), (self.audio(rate=16000), "format"),
                            (self.wav[:-2], "frames"), (self.wav[:-1] + b"x", "reference digest")):
            self.voice["reference"]["sha256"] = digest(data)
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.check(wav=data)

    def test_text_must_match_both_fields_and_original_bytes(self):
        self.voice["reference"]["text"] += " "
        with self.assertRaisesRegex(ValueError, "text"):
            self.check()
        self.voice["clone_prompt_creation"]["ref_text"] = self.voice["reference"]["text"]
        with self.assertRaisesRegex(ValueError, "text"):
            self.check()

    def test_effective_settings_and_identity(self):
        for obj, key, value, error in (
            (self.doc, "canonical_id", "Y", "identity"),
            (self.voice, "model", "preset", "identity"),
            (self.voice, "mode", "preset", "identity"),
            (self.voice, "revision", "r2", "identity"),
            (self.replay["seed_setting"], "question", 43, "seed"),
            *((self.voice["generation_call"], key, 1, key) for key in SAMPLE_KEYS)
        ):
            before = obj.get(key)
            obj[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, error):
                self.check()
            if before is None:
                del obj[key]
            else:
                obj[key] = before
        del self.replay["effective_generation_defaults_merged"]["top_p"]
        with self.assertRaises(KeyError):
            self.check()

    def test_duplicate_field_and_unreviewed_contract_change(self):
        with self.assertRaisesRegex(ValueError, "duplicate field"):
            self.check(contract=b'{"canonical_id":"X",' + self.encoded()[1:])
        self.doc["extra"] = 1
        with self.assertRaisesRegex(ValueError, "contract digest"):
            self.check()
