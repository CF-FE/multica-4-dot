"""Synthetic Base inference. No real voice, GPU or service."""
from hashlib import sha256
import io
import json
import os
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4
import wave

import managed_voice as voice
import test_managed_voice


class BaseRuntime(unittest.TestCase):
    def setUp(self):
        test_managed_voice.Managed.setUp(self)
        ctx = self.ctx
        ctx.runtime = SimpleNamespace(CURRENT_CONTROLS_SHA="fixture", TOOLS=self.output)
        ctx.model_path = self.output / "base"
        ctx.adapter_sha256 = "test"
        ctx.versions = {}
        ctx.controls.plain = lambda path: None
        ctx.controls.utc = lambda: "fixture"
        ctx.controls.load = Mock()
        samples = dict(temperature=.8, top_p=.9, top_k=50,
                       subtalker_top_k=10, subtalker_top_p=.9, subtalker_temperature=1.)
        settings = dict(samples, do_sample=True, subtalker_dosample=True, max_new_tokens=32)
        slot = dict(id="slot", turn="001", speaker="example")
        phrase = dict(source_slot=slot,spoken_text="原件")
        ctx.units["slot"].update(**phrase, phrases=[phrase], identity_note="A", preset="base_fixed_reference",
                                 language="Chinese",generation=settings,instruct="",seed=12)
        self.job.scope.update(episode="test",text_version="v1")
        self.job.extra["purpose"] = "test"
        stream = io.BytesIO()
        with wave.open(stream,"wb") as out:
            out.setparams((1,2,24000,0,"NONE","not compressed"))
            out.writeframes(bytes([0,64,0,192]))
        wav = stream.getvalue()
        h = sha256(wav).hexdigest()
        th = sha256(b"transcript").hexdigest()
        ctx.base = dict(reference_bytes=wav, reference_text="transcript", approved=True,
                        episode_scope=dict(workspace_id="w", project_id="p",issue_id="i",episode="test",version="v1"),
                        purpose="internal_episode",turns=["P001"],speaker="example",
                        character_id="A", role="A", reference=dict(sha256=h), wav_sha=h, frames=2,
                        approval_id=str(uuid4()), seed=12, sampling=samples, generation=dict(settings),
                        text_sha256=th, text_sha=th, original=dict(sha256="f"*64), model=voice.BASE_ID,
                        model_revision=voice.BASE_REVISION, model_manifest_sha256=voice.MANIFEST_SHA)

    def request(self):
        return self.job.request_binding(self.ctx,"slot",self.output)

    def test_reject_before_dispatch(self):
        for change in (dict(approved=False),dict(role="B"),dict(turns=["P002"]),dict(model=voice.MODEL_ID),
                       dict(reference_bytes=b"x"),dict(reference_text="x"), dict(seed=True),
                       dict(purpose="archive"), dict(approval_id="00000000-0000-0000-0000-000000000000")):
            with patch.dict(self.ctx.base,change),self.assertRaises(ValueError):
                self.request()
        with patch.dict(self.ctx.units["slot"]["generation"],speaker="other"),self.assertRaises(ValueError):
            self.request()
        with patch.dict(self.ctx.base["episode_scope"],project_id="z"),self.assertRaises(ValueError):
            self.request()
        with patch.object(self.ctx,"base",None), self.assertRaises(ValueError):
            self.request()
        self.assertEqual(self.calls,[])

    def test_subject_binds_approval_and_request_excludes_private_material(self):
        version=self.job.subject("slot")["version"]
        with patch.dict(self.ctx.base,approval_id=str(uuid4())):
            self.assertNotEqual(version,self.job.subject("slot")["version"])
        request=self.request()
        self.assertEqual(request["method"],"generate_voice_clone")
        self.assertNotIn("transcript",json.dumps(request))

    def test_extension_cannot_drop_change_or_raise_ceiling(self):
        options = dict(non_streaming_mode=True, repetition_penalty=1.05)
        before = self.job.subject("slot")["version"]
        self.ctx.base["generation"].update(options)
        with self.assertRaises(ValueError):
            self.request()
        settings = self.ctx.units["slot"]["generation"]
        settings.update(options, max_new_tokens=24)
        self.assertNotEqual(before, self.job.subject("slot")["version"])
        self.assertEqual(self.request()["generation"]["max_new_tokens"], 24)
        for change in (dict(repetition_penalty=1.06), dict(non_streaming_mode=1),
                       dict(max_new_tokens=33), dict(extra=True)):
            with patch.dict(settings, change), self.assertRaises(ValueError):
                self.request()

    def test_extended_worker(self):
        options = dict(non_streaming_mode=True, repetition_penalty=1.05)
        self.ctx.base["generation"].update(options)
        self.ctx.units["slot"]["generation"].update(options)
        self.run_worker()

    def test_worker(self):
        self.run_worker()

    def run_worker(self):
        try:
            import numpy as np
        except ModuleNotFoundError:
            self.skipTest("requires NumPy")
        self.output.mkdir()
        request = self.request()
        self.assertEqual(request["generation"], self.ctx.base["generation"])
        request.update(nonce_sha256=sha256(b"x").hexdigest(),session=7,api_action="operation",run_id=str(uuid4()))
        voice.write_new(self.output/"request.json",request)
        model = Mock()
        model.model.config.tts_model_type="base"
        model.get_supported_languages.return_value=["chinese"]
        model.create_voice_clone_prompt.return_value=["fixture"]
        model.generate_voice_clone.return_value=([[.25,-.25]],24000)
        factory = Mock()
        factory.local_factory.return_value.return_value=model
        torch = Mock()
        torch.cuda.device_count.return_value=1
        torch.cuda.mem_get_info.return_value=(6,8)
        torch.version.cuda="12.8"
        modules = {"torch":torch, "quant_factory":factory, "bitsandbytes":Mock(), "qwen_tts":Mock(),
                   "qwen_tts.core.models.modeling_qwen3_tts":Mock(), "qwen_tts.inference.qwen3_tts_tokenizer":Mock(),
                   "transformers":Mock(), "transformers.generation.utils":Mock()}
        def guard(token,req):
            if req["mode"]=="receipt":return self.receipt
            return dict(status="writer_returned",execution="gen")
        self.guard["request"]=guard
        with patch.dict("sys.modules",modules), patch.dict(os.environ,TEST_NONCE="x",TEST_BUDGET="4"), \
             patch.object(voice.random,"seed"), patch.object(np.random,"seed"), patch.object(self.job,"exchange") as ex:
            self.job.worker("slot",lambda:None)
        self.assertEqual(ex.call_count,2)
        model.generate_custom_voice.assert_not_called()
        model.create_voice_clone_prompt.assert_called_once()
        prompt=model.create_voice_clone_prompt.call_args.kwargs
        self.assertEqual(prompt["ref_audio"][0].tolist(),[.5,-.5])
        self.assertEqual(prompt["ref_audio"][1],24000)
        self.assertEqual(prompt["ref_text"],"transcript")
        model.generate_voice_clone.assert_called_once_with(text="原件",language="Chinese",
                                                           voice_clone_prompt=["fixture"],**request["generation"])
