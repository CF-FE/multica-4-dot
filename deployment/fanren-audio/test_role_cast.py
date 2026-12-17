from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import UUID

from role_cast import Cast, LEDGER, PLAN_SCHEMA, VOICE_FIELDS


def uid(value):
    return str(UUID(int=value))


class RoleCastTests(unittest.TestCase):
    def setUp(self):
        self.guarded = self.enterContext(patch.object(Cast, "protected", autospec=True,
                                                        side_effect=lambda obj, action, effect: effect()))
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "episode"
        self.folder.mkdir()
        self.entry = self.root / "v1/role_cast.py"
        self.now = datetime(2026, 12, 13, 7, 0, tzinfo=timezone.utc)
        self.binding = dict(issue_id=uid(1), workspace_id=uid(2), project_id=uid(3), episode="11-07",
                            directory="episode", text_version="v1", source_sha256="0"*64, freeze_sha256="1"*64,
                            slot_id="T013_000_039", text_sha256="2"*64, character_id="C139", preset="Ryan", seed=960901,
                            units=34, scope_id="3"*64, grant_id=uid(4), registration_id=uid(5), maximum_attempts=1,
                            run_id=uid(6), window_id=uid(7), dispatch_id=uid(8))
        self.owner = uid(9)
        self.profiles = dict(workspace_id=uid(2), project_id=uid(3), owner=self.owner, episodes={uid(1): dict(
            episode="11-07", directory="episode", version="v1", source_sha256="0"*64, freeze_sha256="1"*64,
            grant=dict(id=uid(4)), groups={"C139": dict(authorization="first_once", voice="Ryan/960901",
                scope_id="3"*64, targets={"T013_000_039": "2"*64}, units={"T013_000_039": 34})})})
        self.ticket = dict(self.binding, owner_id=self.owner, verified_at=self.now.isoformat(), window=dict(
            id=uid(7), starts_at=self.now.isoformat(), ends_at=(self.now+timedelta(minutes=10)).isoformat(),
            resource="win-work/GPU0", issue_id=uid(1), slot_id="T013_000_039", run_id=uid(6)))

    def cast(self, **updates):
        return Cast({**self.binding, **updates}, root=self.root, entry=self.entry, profiles=self.profiles,
                    clock=lambda: self.now)

    def test_declines_wrong_scope_or_voice(self):
        for changed in (dict(scope_id="4"*64), dict(grant_id=uid(15)), dict(seed=960903), dict(units=True)):
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "scope, slot or voice"):
                self.cast(**changed)

    def test_skip_native_binding_file_but_reconcile_legacy_split_claim(self):
        (self.folder / "cast-first-bind-v2.json").write_text("{}")
        cast = self.cast()
        self.assertEqual(cast.observed()["status"], "unclaimed")
        original = self.folder / "cast-rerecord-v1" / "T013_000_019-r1"
        original.mkdir(parents=True)
        self.assertEqual(cast.observed()["original_claim"], str(original))

    def test_existing_speed_claim_is_read_without_writing(self):
        ledger = self.root / "audio-speed-state"
        ledger.mkdir()
        checkpoint = ledger / "slots.sqlite"
        old = dict(execution=dict(issue_id=uid(1)), slot_id=self.binding["slot_id"])
        with sqlite3.connect(checkpoint) as db:
            db.execute("CREATE TABLE audio_speed_slot_claims (registration_id TEXT, dispatch TEXT)")
            db.execute("INSERT INTO audio_speed_slot_claims VALUES (?, ?)", (uid(15), json.dumps(old)))
        before = checkpoint.read_bytes()
        self.assertEqual(self.cast().observed()["original_claim"], str(checkpoint))
        self.assertEqual(checkpoint.read_bytes(), before)

    def test_partial_original_claim_persists_on_new_release(self):
        cast = self.cast()
        cast.claim.mkdir(parents=True)
        self.entry = self.root / "v2/role_cast.py"
        successor = self.cast(run_id=uid(11), dispatch_id=uid(12), window_id=uid(13))
        self.assertEqual(successor.claim, cast.claim)
        self.assertEqual(successor.submit(lambda: self.fail("must reconcile before any new ticket"))["status"], "reconcile")

    def test_worker_selects_claim_by_grant_even_when_slot_is_shared(self):
        from role_cast import worker_ticket
        issue, slot = self.binding["issue_id"], self.binding["slot_id"]
        self.profiles["episodes"][issue]["retake"] = dict(grant=dict(id=uid(44)), sources={slot:{}})
        def read(grant):
            return worker_ticket(self.root, self.profiles, issue, slot, grant)
        for folder, grant in (("", uid(4)), ("retake-1", uid(44))):
            path = self.folder/LEDGER/folder/"claims"/slot
            path.mkdir(parents=True)
            (path/"attempt.json").write_text(json.dumps(dict(ticket=dict(self.ticket,grant_id=grant),worker_grant_id=grant)))
        self.assertEqual(read(uid(4))["grant_id"], uid(4))
        self.assertEqual(read(uid(44))["grant_id"], uid(44))
        with self.assertRaises(ValueError):
            read(uid(88))
        (path/"attempt.json").write_text(json.dumps(dict(ticket=self.ticket,worker_grant_id=uid(44))))
        with self.assertRaises(ValueError):
            read(uid(44))
        cast = self.cast()
        ctx = SimpleNamespace(runtime=SimpleNamespace(PYTHON="python"),core=SimpleNamespace(RUNTIME=self.root))
        command = cast.command(ctx, str(self.entry))
        self.assertEqual(command[-1], uid(4))
        self.assertEqual(command[:-1], cast.command(ctx, str(self.entry), historical=True))

    def test_retake_preserves_original_and_reconciles_lost_ack(self):
        from role_first import binding
        profile = self.profiles["episodes"][uid(1)]
        group = profile["groups"]["C139"]
        group.update(first="first", representative="reference")
        slot = self.binding["slot_id"]
        first = binding(self.profiles, uid(1), slot)
        original = self.cast(**first)
        original.claim.mkdir(parents=True)
        evidence = original.claim / "attempt.json"
        evidence.write_bytes(b"first")
        profile["retake"] = dict(grant=dict(id=uid(44)), sources={slot:dict(registration_id=first["registration_id"])})
        second = binding(self.profiles, uid(1), slot)
        cast = self.cast(**second)
        self.assertEqual(cast.recording_action, "recording.rework")
        self.assertEqual(self.cast(**first).recording_action, "recording.produce")
        self.assertNotEqual(cast.output, original.output)
        self.assertNotEqual(cast.action_key(), original.action_key())
        with self.assertRaises(ValueError):
            self.cast(**dict(second, registration_id=first["registration_id"]))
        calls = []
        self.fake_profile(cast, calls, launch_failure=RuntimeError("lost acknowledgement"))
        with self.assertRaisesRegex(RuntimeError, "lost acknowledgement"):
            cast.submit(lambda: dict(self.ticket, **second))
        replay = self.cast(**second, run_id=uid(71))
        self.assertEqual(replay.submit(lambda: self.fail("must not take twice"))["status"], "reconcile")
        self.assertEqual(evidence.read_bytes(), b"first")
        self.assertEqual(calls.count("launch"), 1)

    def fake_profile(self, cast, calls, launch_failure=None):
        def acquire(_):
            calls.append("lock")
            return SimpleNamespace(close=lambda: calls.append("unlock") or {"released": True})

        def write_new(path, payload):
            with path.open("x") as stream:
                json.dump(payload, stream)

        def launch(*_):
            calls.append("launch")
            self.assertTrue((cast.claim / "attempt.json").exists())
            if launch_failure:
                raise launch_failure
            cast.output.mkdir()
            return cast.output, {"job": {"status": "isolated"}}

        controls = SimpleNamespace(token_session=lambda: {"Windows_session_id": 1}, Mutex=acquire,
                                   plain=lambda _: None, supervise=lambda *_: None,
                                   NVML=lambda _: SimpleNamespace(close=lambda: calls.append("nvml-closed")))
        core = SimpleNamespace(WALL_SECONDS=180, NVML={}, write_new=write_new,
                               resources=lambda *args: calls.append("resources") or {})
        ctx = SimpleNamespace(core=core, controls=controls)
        self.addCleanup(patch.stopall)
        patch.object(cast, "native_profile", return_value=(None, ctx)).start()
        patch.object(cast, "native_job", return_value=(ctx, SimpleNamespace(launch=launch))).start()

    def test_live_window_short_fails_before_persistent_claim(self):
        cast = self.cast()
        calls = []
        self.fake_profile(cast, calls)
        ticket = dict(self.ticket, window=dict(self.ticket["window"], ends_at=(self.now+timedelta(seconds=180)).isoformat()))
        with self.assertRaisesRegex(ValueError, "window is unavailable"):
            cast.submit(lambda: calls.append("ticket") or ticket)
        self.assertEqual(calls, ["lock", "ticket", "unlock"])
        self.assertFalse((self.folder / LEDGER).exists())

    def test_failed_launch_keeps_single_claim_for_reentry(self):
        cast = self.cast()
        calls = []
        self.fake_profile(cast, calls, launch_failure=RuntimeError("isolated Job failure"))
        with self.assertRaisesRegex(RuntimeError, "isolated Job failure"):
            cast.submit(lambda: calls.append("ticket") or self.ticket)
        self.assertEqual(calls, ["lock", "ticket", "resources", "launch", "nvml-closed", "unlock"])
        self.assertEqual(cast.submit(lambda: self.fail("no new ticket"))["status"], "reconcile")
        self.assertEqual(calls.count("launch"), 1)

    def test_concurrent_claim_in_lock_skips_ticket_and_generation(self):
        cast = self.cast()
        calls = []
        self.fake_profile(cast, calls)
        observations = iter((dict(status="unclaimed"), dict(status="reconcile", reason="other attempt")))
        with patch.object(cast, "observed", side_effect=lambda: next(observations)):
            result = cast.submit(lambda: self.fail("no new ticket"))
        self.assertEqual(result["reason"], "other attempt")
        self.assertEqual(calls, ["lock", "unlock"])


    def test_real_worker_call_binds_both_identity_sets(self):
        cast = self.cast()
        cast.claim.mkdir(parents=True)
        claim = dict(ticket=self.ticket, worker_entry=str(cast.entry), job_id=cast.action_key(),
                     worker_grant_id=cast.binding["grant_id"])
        (cast.claim/"attempt.json").write_text(json.dumps(claim))
        called = []
        claim["managed_adapter"] = "a"*64
        (cast.claim/"attempt.json").write_text(json.dumps(claim))
        serial = SimpleNamespace(worker=lambda slot, check: (check(), called.append(slot)))
        with patch.dict("os.environ", FANREN_ROLE_CAST_NONCE="isolated"), \
                patch.object(cast, "native_profile", return_value=None), \
                patch.object(cast, "native_job", return_value=(None, serial)):
            cast.worker()
            self.guarded.assert_not_called()
            for field in ("dispatch_id","run_id","window_id","issue_id","grant_id"):
                altered = dict(claim, ticket={**self.ticket, field:uid(36)})
                (cast.claim/"attempt.json").write_text(json.dumps(altered))
                with self.assertRaises(ValueError):
                    cast.worker()
        self.assertEqual(called, [cast.slot])

    def test_missing_generation_alone_does_not_reopen_claim(self):
        cast = self.cast()
        cast.claim.mkdir(parents=True)
        cast.output.mkdir(parents=True)
        with self.assertRaises(ValueError):
            cast.verify_before_model()
        self.assertEqual(cast.observed()["status"], "reconcile")

    def synthetic_job(self):
        text = "甲" * 34 + "！"
        digest = sha256(text.encode()).hexdigest()
        self.profiles["episodes"][uid(1)]["groups"]["C139"]["targets"][self.binding["slot_id"]] = digest
        cast = self.cast(text_sha256=digest)
        generation = dict(do_sample=True, temperature=0.8, max_new_tokens=480)
        original = {**cast.binding, "identity_note": "C139", "preset_voice_dialect": None, "language": "Chinese",
                    "model": "test-voice", "model_revision": "1", "model_manifest_sha256": "5"*64,
                    "model_path": str(self.root/"mock-model"), "generation": generation, "spoken_text": "样例。"}
        source = dict(id=cast.slot, sha256=digest)
        episode = SimpleNamespace(SCOPE=cast.binding, engine=SimpleNamespace(source_slot=lambda *_: source),
                                  ROLES={"测试": dict(character_id="C139", instruct="沉稳。")},
                                  EPISODE=self.folder, FIRST_SHA="1"*64)
        row = dict(spoken_text=text, speaker="测试", evidence="fixture", performance="确认前情")
        ctx = SimpleNamespace(adapter_sha256="e"*64, runtime=SimpleNamespace(CURRENT_CONTROLS_SHA="e"*64),rows={cast.turn: row}, controls=None, versions={}, model_path=Path(original["model_path"]),
                              core=SimpleNamespace(pin=lambda *_: json.dumps(original)))
        serial = SimpleNamespace(base=SimpleNamespace(MODEL_ID=original["model"], MODEL_REVISION=original["model_revision"],
                                 MANIFEST_SHA=original["model_manifest_sha256"], provenance=lambda _: {}))
        plan = dict(schema=PLAN_SCHEMA, status="ready", text_sha256=digest, maximum_generation_calls=1,
                    policy_version="3"*64, policy_file_sha256="4"*64, draft_instruction="按原词自然接话。",
                    voice={key: original[key] for key in VOICE_FIELDS}, generation=dict(generation, max_new_tokens=160))
        self.addCleanup(patch.stopall)
        for k in ("MODEL_ID", "MODEL_REVISION", "MANIFEST_SHA"):
            patch("role_cast.managed_voice."+k, getattr(serial.base, k)).start()
        return cast, (episode, ctx), plan

    def test_original_request_stays_legacy_and_new_worker_reads_frozen_plan(self):
        cast, native, plan = self.synthetic_job()
        claim = dict(ticket=self.ticket, worker_entry=str(cast.entry), job_id=cast.action_key())
        def request():
            context, serial = cast.native_job(native, claim)
            return serial.request_binding(context, cast.slot, cast.output)

        with patch.object(cast, "plan_generation", side_effect=AssertionError("do not replan on read")):
            legacy = request()
        self.assertEqual(legacy["schema"], "fanren.role-first-slot.v1")
        self.assertNotIn("generation_plan", legacy)
        self.assertEqual(legacy["generation"]["max_new_tokens"], 480)

        with patch.object(cast, "plan_generation", return_value=plan) as planned:
            cast.native_job(native, claim, plan_new=True)
        planned.assert_called_once()
        with patch.object(cast, "plan_generation", side_effect=AssertionError("do not replan on read")):
            current = request()
        self.assertEqual(current["schema"], "fanren.role-first-slot.v2")
        self.assertEqual(current["generation_plan"], plan)
        self.assertEqual(current["generation"]["max_new_tokens"], 160)
        self.assertEqual(current["instruct"], plan["draft_instruction"])
        for key in ("spoken_text", "phrases", "preset", "seed", "language", "max_generation_calls"):
            self.assertEqual(current[key], legacy[key])

        for override in (dict(generation=dict(plan["generation"], temperature=1.1)),
                         dict(generation=dict(plan["generation"], max_new_tokens=481)),
                         dict(voice=dict(plan["voice"], seed=960903))):
            with self.subTest(override=override), self.assertRaisesRegex(ValueError, "frozen speech or voice"):
                claim["generation_plan"] = dict(plan, **override)
                request()

    def test_unready_plan_stops_before_slot_is_claimed(self):
        cast = self.cast()
        calls = []
        self.fake_profile(cast, calls)
        with patch.object(cast, "native_job", side_effect=ValueError("generation ceiling")):
            with self.assertRaisesRegex(ValueError, "generation ceiling"):
                cast.submit(lambda: calls.append("ticket") or self.ticket)
        self.assertEqual(calls, ["lock", "ticket", "unlock"])
        self.assertFalse((self.folder/LEDGER).exists())

    def test_quality_routes_integrity_and_pace_independently(self):
        cast = self.cast()
        digest = "a"*64
        integrity, measurement = {}, dict(artifact_sha256=digest, sample_rate_hz=24000, status="below_minimum")
        modules = {
            "audio_integrity": SimpleNamespace(check_audio=lambda *args, **kwargs: integrity),
            "audio_pace": SimpleNamespace(measure_wav=lambda *args, **kwargs: measurement),
            "audio_pace_policy": SimpleNamespace(with_listening_requirement=lambda pace, _: pace),
        }
        with patch.dict("sys.modules", modules), patch.object(cast, "pace_context", return_value=({}, {}, "1"*64)):
            for status, passed, editable, expected in (
                    ("technical_hold", False, False, "quality_hold"),
                    ("awaiting_evidence", False, False, "awaiting_listening"),
                    ("verified", True, False, "quality_hold"),
                    ("verified", True, True, "repair_candidate")):
                with self.subTest(status=status, editable=editable):
                    integrity.update(status=status, integrity_pass=passed, allow_speed_edit=editable)
                    result = cast.assess(cast.output, digest, dict(max_new_tokens=160))
                    self.assertEqual(result["disposition"], expected)
                    self.assertEqual(result["integrity"], integrity)
                    self.assertEqual(result["pace"]["status"], "below_minimum")
            measurement["status"] = "meets_minimum"
            self.assertEqual(cast.assess(cast.output, digest, dict(max_new_tokens=160))["disposition"], "review_candidate")


if __name__ == "__main__":
    unittest.main()
