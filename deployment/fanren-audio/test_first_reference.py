"""Synthetic mixed profiles. No actual approvals, files or voice model."""
import unittest
from unittest.mock import patch

import first_episode as fe
import first_reference as fr
import managed_voice as mv
import test_first_episode as fixtures


class MixedReferenceTests(unittest.TestCase):
    put = fixtures.FirstEpisodeTests.put
    slot = fixtures.FirstEpisodeTests.slot
    index_fixture = fixtures.FirstEpisodeTests.index_fixture

    def read(self, ref):
        return fe.load(fe.asset(self.inputs, ref))

    def setUp(self):
        fixtures.FirstEpisodeTests.setUp(self)
        self.enterContext(patch.object(mv, "BASE_ID", "synthetic-base", create=True))
        self.enterContext(patch.object(mv, "BASE_REVISION", "synthetic-rev", create=True))
        ref = self.spec["contracts"]["甲"]
        self.contract = c = self.read(ref)
        self.registry = self.read(self.spec["registry"])
        self.wav = fe.asset(self.inputs, c["reference"])
        self.text = "合成文本。"
        sample = dict(zip(fr.SAMPLE_KEYS, (0.6, 0.8, 40, 0.8, 1.0, 50)))
        voice = dict(mode="base_fixed_reference", model=mv.BASE_ID, revision=mv.BASE_REVISION,
                     reference=dict(text=self.text, sha256=fe.digest(self.wav)),
                     clone_prompt_creation=dict(ref_text=self.text), generation_call=dict(top_k=40))
        self.original = dict(canonical_id="C1", selected_voice=voice, replay_evidence=dict(
            seed_setting=dict(question=1), effective_generation_defaults_merged=sample))
        generation = dict(sample, max_new_tokens=512, do_sample=True, subtalker_dosample=True)
        c.update(model=mv.BASE_ID, model_revision=mv.BASE_REVISION, preset="base_fixed_reference",
                 preset_voice_dialect="", instruct="", original=self.put("raw.json", self.original),
                 generation=generation.copy())
        self.approved = dict(schema="fanren.base-approval/v1", episode_scope=self.common,
            approved=True, purpose="internal_episode", turns=["P001","P003","P004"], role="C1",
            speaker="甲", registry_id=c["registry_id"], approval_id=c["approval_id"], revision="1",
            contract_sha=c["original"]["sha256"], model=mv.BASE_ID, model_revision=mv.BASE_REVISION,
            model_manifest_sha256=mv.MANIFEST_SHA, seed=1, sampling=sample.copy(),
            wav_sha=fe.digest(self.wav), text_sha=fe.digest(self.text.encode()),
            frames=120, rate=24000, generation=generation)
        self.rebind()

    def rebind(self):
        # Attacker can rewrite candidate and local index, not the attested snapshot.
        ref = self.spec["contracts"]["甲"]
        ref.update(self.put(ref["file"], self.contract))
        approved = self.put("approved.json", self.approved)
        self.spec["base_approvals"] = {"C1": approved}
        self.registry["references"]["sample1"].update(contract_sha256=ref["sha256"],
                                                      base_approval_sha256=approved["sha256"])
        self.spec["registry"] = self.put("registry.json", self.registry)

    def compile(self):
        return fe.compile_profile(self.spec, self.inputs)[2]

    def test_mixed_voices_rechecked_at_use(self):
        roles = self.compile()
        self.assertNotIn("base", roles["乙"])
        base = roles["甲"]["base"]
        self.assertNotIn(self.text, str(base))
        material = fr.runtime_input(self.inputs, base)
        self.assertEqual(material["reference_text"], self.text)
        self.assertEqual(material["reference_bytes"], self.wav)
        self.put("ref1.wav", self.wav[:-1]+b"x")
        with self.assertRaisesRegex(ValueError, "hash mismatch"):
            fr.runtime_input(self.inputs, base)

    def test_missing_snapshot(self):
        del self.spec["base_approvals"]
        with self.assertRaises(ValueError):
            self.compile()

    def test_snapshot_scope(self):
        for key, value in dict(role="C2", purpose="audition", approved=1,
                               turns=["P001"], approval_id=fixtures.uid(32),
                               speaker="乙", text_sha="a"*64, frames=240, rate=16000).items():
            with self.subTest(key=key):
                old = self.approved[key]
                self.approved[key] = value
                self.rebind()
                with self.assertRaises(ValueError):
                    self.compile()
                self.approved[key] = old

    def test_rehashed_substitution(self):
        self.original["selected_voice"]["clone_prompt_creation"]["ref_text"] += "改"
        self.contract["original"] = self.put("raw.json", self.original)
        self.rebind()
        with self.assertRaisesRegex(ValueError, "approval"):
            self.compile()
        self.approved["contract_sha"] = self.contract["original"]["sha256"]
        self.rebind()
        with self.assertRaisesRegex(ValueError, "text or audio"):
            self.compile()

    def test_model_or_sampling_substitution(self):
        for key,value in dict(model=mv.MODEL_ID, model_revision="other", preset="other",
                              seed=True, instruct="other", language="other").items():
            with self.subTest(key=key):
                old = self.contract[key]
                self.contract[key] = value
                self.rebind()
                with self.assertRaises(ValueError):
                    self.compile()
                self.contract[key] = old
        self.contract["generation"]["top_k"] += 1
        self.rebind()
        with self.assertRaisesRegex(ValueError, "approval"):
            self.compile()
