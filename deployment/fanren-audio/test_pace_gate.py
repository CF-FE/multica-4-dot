"""Only isolated WAVs, no network, agent actions or tickets."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import wave
from zipfile import ZipFile

import audio_cycle as cycle
import pace_gate as gate


class GateTests(unittest.TestCase):
    def test_resume_checks_existing_claim_before_remeasurement_and_blocks_new_writes(self):
        from contextlib import nullcontext
        h = Mock(issue="card", assert_run=Mock())
        h.thread.comments={}
        h.site = SimpleNamespace(workspace_id="w", project_id="p", question_key="speed-prior",
                                 prior_registration_id="prior", facts={"segment_id":"P028","line_text":"abc"})
        h.pilot.state.return_value = ({}, None, {})
        db = Mock()
        h.pilot.rules.transaction.return_value = nullcontext(db)
        db.execute.return_value.fetchone.return_value = {"receipt":'{"target":{"registration_revision":2}}'}
        for state in ("complete", "reconcile"):
            h.check.return_value = {"status":state}
            self.assertEqual(cycle.Owner.resume(h, "next"), {"status":state})
            h.pace_hold.assert_not_called()
        h.check.return_value = {"status":"unclaimed"}
        h.pace_hold.return_value = {"status":"listening_required"}
        self.assertEqual(cycle.Owner.resume(h, "next"), h.pace_hold.return_value)
        h.pace_hold.assert_called_once_with("prior")
        h.register.assert_not_called()
        h.launch.assert_not_called()
        h.ready.assert_not_called()

    def test_native_download_uses_supported_flags(self):
        h = SimpleNamespace(cli="multica", site=SimpleNamespace(workspace_id="w"))
        with patch.object(cycle, "checked_json") as cli:
            cycle.Owner.native(h, "attachment","download","id","-o","dir")
            cli.assert_called_with(["multica","--workspace-id","w","attachment","download","id","-o","dir"])

    def test_real_cli_current_floor_hash_and_timing(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "cycle/locks").mkdir(parents=True)
            def download(*args):
                self.assertEqual(args[:2], ("attachment", "download"))
                (Path(args[-1]) / "source.wav").write_bytes(payload)
                return {"id":args[2]}
            attachment = dict(id="e9d7e588-00cf-4249-bd9c-68540ac60912", issue_id="i",
                              comment_id="c", filename="source.wav", content_type="audio/wave",
                              workspace_id="w", uploader_type="agent", uploader_id="owner",
                              created_at="2026-01-01T12:00:00Z")
            host = SimpleNamespace(issue="i", root=root, native=download,
                                   thread=SimpleNamespace(site=SimpleNamespace(task_id="i", workspace_id="w"),
                                       comments={"c": {"id":"c", "author_type":"agent", "author_id":"owner",
                                                        "created_at":attachment["created_at"], "attachments":[attachment]}}))
            standard = dict(slots=[dict(pronounced_han_characters=22)], minimum_ratio_bps=8000,
                            measurement_unit="pronounced_han_characters/second", reference_id="ref",
                            reference_characters=47, reference_effective_frames=262800,
                            reference_sample_rate_hz=24000, method="rms-dbfs-minus40-10ms-trim-outer-silence")
            policy = json.dumps(dict(minimum_ratio_bps=7500, target_minimum_ratio_bps=9500,
                                     target_maximum_ratio_bps=10500)).encode()
            with patch.object(gate, "MEASURE", gate.PROJECT / "scripts/dialogue_pace.py"):
                for frames, expected in [(162960, "meets_minimum"), (180000, "below_minimum")]:
                    with wave.open(str(root / "audio.wav"), "wb") as out:
                        out.setparams((1, 2, 24000, 0, "NONE", "PCM"))
                        out.writeframes(b"\x00\x04" * frames)
                    payload = (root / "audio.wav").read_bytes()
                    attachment["size_bytes"] = len(payload)
                    digest = hashlib.sha256(payload).hexdigest()
                    m = dict(segments=[dict(sha256=digest)], artifact_sha256=digest,
                             effective_frames=frames, sample_rate_hz=24000)
                    result = gate.remeasure(host, "c", standard, m, policy)
                    self.assertEqual(result["status"], expected)
                    self.assertEqual(result["adjacent_listening_required"], expected == "meets_minimum")
                    self.assertEqual(standard["minimum_ratio_bps"], 8000)
                    with self.assertRaises(ValueError):
                        gate.remeasure(host, "c", standard, dict(m, effective_frames=1), policy)
                    payload += b"altered"
                    with self.assertRaises(ValueError):
                        gate.remeasure(host, "c", standard, m, policy)
                attachment["issue_id"] = "foreign"
                with self.assertRaises(ValueError):
                    gate.remeasure(host, "c", standard, m, policy)

    def test_review_zip_selects_only_the_verified_whole_turn(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "cycle/locks").mkdir(parents=True)
            attachment = dict(id="e9d7e588-00cf-4249-bd9c-68540ac60912", issue_id="i", comment_id="c",
                              filename="review.zip", content_type="application/zip", workspace_id="w",
                              uploader_type="agent", uploader_id="owner", created_at="2026-01-01T12:00:00Z")
            original = {"id": "c", "author_type": "agent", "author_id": "owner",
                        "created_at": attachment["created_at"], "attachments": [attachment]}
            def download(*args):
                self.assertEqual(args[:4], ("attachment", "download", attachment["id"], "-o"))
                (Path(args[-1]) / attachment["filename"]).write_bytes(package)
                return {"id": attachment["id"]}
            host = SimpleNamespace(issue="i", root=root, native=download,
                thread=SimpleNamespace(site=SimpleNamespace(task_id="i", workspace_id="w"), comments={"c": original}))
            frames = 180000
            with wave.open(str(root / "original.wav"), "wb") as out:
                out.setparams((1, 2, 24000, 0, "NONE", "PCM"))
                out.writeframes(b"\x00\x04" * frames)
            wav = (root / "original.wav").read_bytes()
            artifact = hashlib.sha256(wav).hexdigest()
            m = dict(segments=[dict(sha256=artifact)], artifact_sha256=artifact, effective_frames=frames, sample_rate_hz=24000)
            standard = dict(slots=[dict(pronounced_han_characters=22)], minimum_ratio_bps=9000,
                            measurement_unit="pronounced_han_characters/second", reference_id="ref",
                            reference_characters=47, reference_effective_frames=262800, reference_sample_rate_hz=24000)
            policy = json.dumps(dict(minimum_ratio_bps=7500, target_minimum_ratio_bps=9500,
                                     target_maximum_ratio_bps=10500)).encode()

            def archive(members):
                path = root / "review.zip"
                with ZipFile(path, "w") as z:
                    for name, data in members:
                        z.writestr(name, data)
                return path.read_bytes()

            members = [("P022.wav", wav + b"left"), ("take.wav", wav), ("P024.wav", wav + b"right")]
            with patch.object(gate, "MEASURE", gate.PROJECT / "scripts/dialogue_pace.py"):
                for label, package, error in (
                    ("unique", archive(members), None),
                    ("same digest in two members", archive(members + [("backup.wav", wav)]), "ambiguous original WAV"),
                    ("wrong digest", archive([("take.wav", wav + b"wrong")]), "ambiguous original WAV"),
                    ("damaged ZIP", archive(members).replace(b"\x00\x04" * 4, b"\x00\x05" * 4, 1), "invalid original ZIP"),
                ):
                    with self.subTest(label=label):
                        attachment["size_bytes"] = len(package)
                        pinned = {"sha256:" + hashlib.sha256(package).hexdigest()}
                        if error:
                            with self.assertRaisesRegex(ValueError, error):
                                gate.remeasure(host, "c", standard, m, policy, package_refs=pinned)
                        else:
                            sources = []
                            result = gate.remeasure(host, "c", standard, m, policy, sources=sources, package_refs=pinned)
                            self.assertEqual((result["member_path"], result["artifact_sha256"], result["status"]),
                                             ("take.wav", artifact, "below_minimum"))
                            self.assertEqual(sources[0][0], wav)
                            self.assertEqual(standard["minimum_ratio_bps"], 9000)
                            with self.assertRaisesRegex(ValueError, "original ZIP SHA-256"):
                                gate.remeasure(host, "c", standard, m, policy, package_refs={"sha256:" + "0" * 64})

    def test_same_scope_history_and_mismatches(self):
        def site(prior, voice="Dylan"):
            return SimpleNamespace(task_id="i", unit_id="u", origin=SimpleNamespace(parent_comment_id="p"),
                prior_registration_id=prior, question_key="speed-"+str(prior),
                facts=dict(transcript_revision="v2", transcript_sha256="hash", line_text="a",
                           voice_reference=voice, segment_id="s", episode_id="e", segments=["a"]))
        history = {"latest": site("prior"), "prior": site(None)}
        class Host:
            def select(self, reg):
                self.site = history[reg]
                self.thread, self.prep = reg, {}
            def find_successor(self, reg):
                return "latest"
        h = Host()
        h.select("latest")
        source = Mock()
        source.carried_standard.side_effect = [
            ({"reference_id": "C001", "minimum_ratio_bps": minimum}, None)
            for minimum in (8000, 7500)
        ]
        with patch.dict(sys.modules, audio_speed_renewal=source), patch.object(gate, "candidate") as read:
            read.side_effect = lambda h, r, s, p, **kwargs: dict(status="below_minimum" if r=="latest" else "meets_minimum")
            result = gate.recheck(h, "latest")
            self.assertEqual(result, {
                "status": "listening_required",
                "registration_id": "prior",
                "policy_sha256": hashlib.sha256(gate.POLICY.read_bytes()).hexdigest(),
                "measurements": [{"status": "below_minimum"}, {"status": "meets_minimum"}],
            })
            self.assertEqual([c.args[2]["minimum_ratio_bps"] for c in read.call_args_list], [8000, 7500])
            self.assertIs(h.site, history["latest"])
            history["prior"] = site(None, "other")
            source.carried_standard.side_effect = None
            source.carried_standard.return_value = ({"reference_id": "C001"}, None)
            with self.assertRaisesRegex(ValueError, "scope"):
                gate.recheck(h, "latest")
            history["prior"] = site(None)
            source.carried_standard.side_effect = [({"reference_id":r},None) for r in ("C001","C002")]
            with self.assertRaisesRegex(ValueError, "reference"):
                gate.recheck(h, "latest")

    def test_match_does_not_prepare_or_reserve_and_handoff_is_reused(self):
        h = Mock(agent="owner", issue="issue", run="run")
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        h.root = Path(tmp.name)
        (h.root/"cycle/locks").mkdir(parents=True)
        h.parent = "p"
        h.find_successor.return_value = None
        prior = "e9d7e588-00cf-4249-bd9c-68540ac60912"
        result = dict(status="listening_required", registration_id=prior, measurements=[])
        h.pace_hold.return_value = result
        self.assertEqual(cycle.advance(h, "latest", "new"), result)
        h.plan.assert_not_called()
        h.freeze.assert_not_called()
        h.resume.assert_not_called()
        h.schedule.side_effect = lambda *a: cycle.Owner.schedule(h,*a)
        rows = []
        def native(*args):
            if args[2] == "list":
                return rows[:]
            self.assertEqual(args[2], "create")
            rows.append(dict(id="w", agent_id=h.agent, source_agent_id=h.agent,
                             instruction=args[-1], filter_task_id=h.run))
            return rows[-1]
        h.native.side_effect = native
        for expected in ("scheduled","existing_wakeup"):
            self.assertEqual(cycle.Owner.listen(h, result)["handoff"]["status"], expected)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["instruction"].startswith("FANREN-CYCLE/1 listen "+prior+"\n"))
        self.assertNotIn("audio-cycle", rows[0]["instruction"])
