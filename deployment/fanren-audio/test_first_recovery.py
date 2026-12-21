import unittest
from copy import deepcopy

import first_recovery
import managed_voice
import first_reference
import first_episode
import test_first_access as fixture


class Recovery(unittest.TestCase):
    put = fixture.Access.put
    slot = fixture.Access.slot
    read = fixture.Access.read
    index_fixture = fixture.Access.index_fixture
    rebind = fixture.Access.rebind

    def setUp(self):
        fixture.Access.setUp(self)
        self.data = dict(scope=self.common, purpose="internal_episode", role="C1",
                         valid_until="2099-01-01T00:00:00+00:00",
                         original=self.contract["original"], reference=self.contract["reference"],
                         **{k:self.approved[k] for k in ("text_sha", "seed", "frames", "sampling")})
        self.export["valid_until"] = self.data["valid_until"]

    def check(self, doc=None):
        if doc is not None:
            self.data.update(library_reader=self.spec["library_reader"], library=self.put("export.json", doc))
        request = self.put("request.json", self.data)
        return first_recovery.compare(self.inputs, request["file"], request["sha256"])

    def rebuild(self):
        pin = dict(revision="rebuilt-v1", basis_sha256=first_episode.digest(b"reviewed source"))
        recipe = deepcopy(self.original)
        del recipe["replay_evidence"]
        recipe.update(schema=first_reference.REBUILT, reconstruction=pin, seed=self.data["seed"])
        recipe["selected_voice"]["generation_call"] = deepcopy(self.contract["generation"])
        del self.data["original"], self.data["sampling"]
        self.data.update(reconstruction=pin, generation=self.contract["generation"],
                         recipe=self.put("recipe.json", recipe))
        return recipe

    def test_extended_rebuild_requires_new_review_and_approval(self):
        options = dict(repetition_penalty=1.05, non_streaming_mode=True)
        self.contract["generation"].update(options)
        self.approved["generation"].update(options)
        self.check_new_approval()

    def test_original_options_need_explicit_matching_inputs(self):
        self.original["selected_voice"]["generation_call"]["non_streaming_mode"] = True
        defaults = self.original["replay_evidence"]["effective_generation_defaults_merged"]
        defaults["repetition_penalty"] = 1.05
        self.data["original"] = self.put("original.json", self.original)
        with self.assertRaises(ValueError):
            self.check()
        self.data["generation"] = dict(self.contract["generation"], non_streaming_mode=True,
                                       repetition_penalty=1.05)
        self.assertFalse(self.check()["active"])
        self.data["generation"]["repetition_penalty"] = 1.1
        with self.assertRaises(ValueError):
            self.check()

    def test_no_partial_or_invalid_extension(self):
        for options in (dict(non_streaming_mode=True), dict(repetition_penalty=1.05),
                        dict(repetition_penalty=1.05, non_streaming_mode=1),
                        dict(repetition_penalty=1.05, non_streaming_mode=False),
                        dict(non_streaming_mode=True, repetition_penalty=True),
                        dict(non_streaming_mode=True, repetition_penalty=0),
                        dict(non_streaming_mode=True, repetition_penalty=float("inf"))):
            with self.subTest(options=options), self.assertRaises(ValueError):
                managed_voice.check_base_generation(dict(self.contract["generation"], **options))

    def test_rebuild_from_pinned_preflight(self):
        h, pack = first_episode.digest, first_episode.canonical
        generation = dict(self.contract["generation"], non_streaming_mode=True, repetition_penalty=1.05)
        seed = self.data["seed"]
        historical = self.data.pop("original")["sha256"]
        raw = pack(dict(mode="check", voice="A_B", base_revision=managed_voice.BASE_REVISION,
                        contract_sha256=historical, reference_sha256=h(self.wav),
                        reference_text_sha256=h(self.text.encode()), generation=generation, seed=seed))
        pins = dict(role="C1", voice="A_B", revision="candidate-1", basis_sha256=h(raw),
                    historical_contract_sha=historical, generation_sha256=h(pack(dict(seed=seed, generation=generation))))
        recipe = first_recovery.recipe_from_preflight(raw, self.wav, self.text, **pins)
        self.assertNotIn(b"replay_evidence", recipe)
        del self.data["sampling"]
        self.data.update(generation=generation, recipe=self.put("new.json", first_episode.load(recipe)),
                         reconstruction=dict(revision=pins["revision"], basis_sha256=h(raw)))
        receipt = self.check()
        self.assertEqual(receipt["generation_sha256"], pins["generation_sha256"])
        self.assertFalse(receipt["active"] or receipt["historical_original_verified"])
        for change in (dict(voice="other"), dict(generation_sha256="0"*64),
                       dict(basis_sha256="0"*64), dict(historical_contract_sha="0"*64)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                first_recovery.recipe_from_preflight(raw, self.wav, self.text, **{**pins, **change})
        with self.assertRaises(ValueError):
            first_recovery.recipe_from_preflight(raw, self.wav, self.text+" ", **pins)
        for key in ("non_streaming_mode", "repetition_penalty"):
            del generation[key]
        with self.assertRaises(ValueError):
            self.check()

    def test_rebuild_requires_new_review_and_approval(self):
        self.check_new_approval()

    def check_new_approval(self):
        self.rebuild()
        candidate = self.check()
        self.assertFalse(candidate["historical_original_verified"])
        self.assertFalse(candidate["active"] or candidate["execution_permitted"] or candidate["write_permitted"])
        self.assertNotIn("approval_id", candidate)
        self.assertNotIn(self.text, str(candidate))
        self.contract.update(original=self.data["recipe"], reconstruction=self.data["reconstruction"])
        self.approved["contract_sha"] = candidate["contract_sha"]
        self.rebind()
        with self.assertRaisesRegex(ValueError, "approval"):
            first_episode.compile_profile(self.spec, self.inputs)
        self.approved.update(schema="fanren.rebuilt-base-approval/v1",
                             reconstruction=self.data["reconstruction"])
        self.rebind()
        base = first_episode.compile_profile(self.spec, self.inputs)[2]["甲"]["base"]
        material = first_reference.runtime_input(self.inputs, base)
        self.assertEqual(material["reference_text"], self.text)
        self.assertEqual(material["reference_bytes"], self.wav)
        self.put(self.data["reference"]["file"], self.wav[:-1]+b"x")
        with self.assertRaises(ValueError):
            first_reference.runtime_input(self.inputs, base)

    def test_synthetic_narrator_candidate_is_not_a_restored_asset(self):
        import io
        import wave
        with io.BytesIO() as buff:
            with wave.open(buff, "wb") as wav:
                wav.setparams((1, 2, 24000, 0, "NONE", ""))
                wav.writeframes(bytes(160800 * 2))
            raw = buff.getvalue()
        self.assertEqual(len(raw), 321644)
        text = "测" * 31
        self.data.update(role="NARRATOR", seed=20261030, frames=160800,
                         text_sha=first_episode.digest(text.encode()),
                         reference=self.put("synthetic.wav", raw))
        doc = self.rebuild()
        doc["canonical_id"] = self.data["role"]
        voice = doc["selected_voice"]
        voice["reference"].update(text=text, sha256=self.data["reference"]["sha256"])
        voice["clone_prompt_creation"]["ref_text"] = text
        self.data["recipe"] = self.put("recipe.json", doc)
        result = self.check()
        self.assertEqual(result["role"], "NARRATOR")
        self.assertFalse(result["active"] or result["historical_original_verified"])
        voice["clone_prompt_creation"]["ref_text"] += " "
        self.data["recipe"] = self.put("recipe.json", doc)
        with self.assertRaisesRegex(ValueError, "text or audio"):
            self.check()

    def test_no_implicit_rebuild_or_legacy_library(self):
        candidate = deepcopy(self.original)
        del candidate["replay_evidence"]
        candidate["seed"] = self.data["seed"]
        self.data["original"] = self.put("incomplete.json", candidate)
        with self.assertRaisesRegex(ValueError, "replay evidence"):
            self.check()
        self.rebuild()
        with self.assertRaisesRegex(ValueError, "candidate only"):
            self.check(self.export)

    def test_rebuilt_inputs_reject_conflicts_and_omissions(self):
        recipe = self.rebuild()
        for change in (lambda d: d.update(seed=True),
                       lambda d: d.update(replay_evidence={}),
                       lambda d: d.update(schema="unknown"),
                       lambda d: d["reconstruction"].update(revision="v2"),
                       lambda d: d["reconstruction"].update(basis_sha256="f"*64),
                       lambda d: d["selected_voice"]["generation_call"].pop("top_p"),
                       lambda d: d["selected_voice"]["generation_call"].update(do_sample=False),
                       lambda d: d["selected_voice"]["reference"].update(text=self.text+" ")):
            bad = deepcopy(recipe)
            change(bad)
            self.data["recipe"] = self.put("recipe.json", bad)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check()

    def test_no_legacy_numbers_or_implicit_absence(self):
        result = self.check()
        self.assertEqual(result["next_step"], "independent_source_review")
        self.assertEqual(result["prior_registration"], "unknown")
        self.assertFalse(result["active"])
        self.assertEqual(result["scope"], self.common)
        self.assertNotIn("registry_id", result)
        self.assertNotIn("approval_id", result)
        self.assertNotIn(self.text, str(result))
        self.assertFalse(result["write_permitted"] or result["execution_permitted"])
        with self.assertRaises(ValueError):
            first_recovery.compare(self.inputs, "request.json", "0"*64)

    def test_approved_copies_keep_material_identity_but_not_request_identity(self):
        original = self.check()
        for field, name in (("original", "copy.json"), ("reference", "copy.wav")):
            old = self.data[field]
            (self.inputs / name).write_bytes((self.inputs / old["file"]).read_bytes())
            self.data[field] = dict(old, file=name)
        copy = self.check()
        self.assertEqual(original["material_sha256"], copy["material_sha256"])
        self.assertNotEqual(original["reviewed_sha256"], copy["reviewed_sha256"])
        self.assertFalse(copy["active"] or copy["execution_permitted"] or copy["write_permitted"])
        self.data["reference"]["file"] = "../copy.wav"
        with self.assertRaises(ValueError):
            self.check()

    def test_candidate_is_project_scoped_and_never_a_readback(self):
        candidate = self.check()
        self.assertEqual(candidate, self.check())
        self.data["scope"] = dict(self.common, episode="09-02",issue_id=fixture.uid(75))
        other = self.check()
        self.assertEqual(other["material_sha256"],candidate["material_sha256"])
        self.assertNotEqual(other["reviewed_sha256"],candidate["reviewed_sha256"])
        self.assertFalse(other["execution_permitted"])
        self.data["scope"] = dict(self.common, project_id=fixture.uid(76))
        self.assertNotEqual(self.check()["material_sha256"],candidate["material_sha256"])
        self.data["scope"] = dict(self.common, private_path="not for disclosure")
        with self.assertRaises(ValueError):
            self.check()
        self.data["scope"] = self.common
        with self.assertRaises(ValueError):
            self.check(dict(candidate,active=True))
        self.spec["library"]=self.put("candidate.json",dict(candidate,active=True))
        with self.assertRaises(ValueError):
            fixture.registry.binding(self.spec,self.inputs)

    def test_reuse_and_conflicts(self):
        self.assertEqual(self.check(self.export)["next_step"], "reuse_review")
        for change in (dict(scope={}), dict(references={}), dict(active=False), dict(reader=fixture.uid(4)),
                       dict(purpose="audition"), dict(valid_until="2000-01-01T00:00:00Z")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(dict(self.export, **change))
        self.export["references"]["C1"]["wav_sha"] = "0"*64
        with self.assertRaises(ValueError):
            self.check(self.export)

    def test_wrong_original_or_expired(self):
        for key, bad in (("text_sha", "f"*64), ("role", "C2"), ("valid_until", "2001-01-01T00:00:00Z")):
            old = self.data[key]
            self.data[key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            self.data[key] = old
        self.put(self.data["reference"]["file"], self.wav[:-1]+b"x")
        with self.assertRaises(ValueError):
            self.check()
