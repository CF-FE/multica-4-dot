"""Synthetic only. No live credential, model or production slot."""
from hashlib import sha256
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

HERE = Path(__file__).resolve().parent
if (HERE / "audio_speed_supervisor.py").is_file():
    sys.path.insert(0, str(HERE))
else:
    sys.path[:0] = [str(HERE.parent/"win"), str(HERE.parent/"common"), str(HERE.parents[1]),
                    str(HERE.parents[4]/"fanren-work/scripts")]
import audio_speed_supervisor as s
import managed_voice


def uid(n):
    return str(UUID(int=n))


class Managed(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name).resolve()
        (self.root/"audio-speed-state").mkdir()
        (self.root/"audio-speed-state/slots.sqlite").touch()
        self.policy = json.loads((HERE/"policy-fixture.json").read_bytes())
        self.policy["workspace_root"] = str(self.root)
        p = self.policy["audio_managed_profiles"]["bindings"][0]
        self.site = dict(workspace_id=self.policy["workspace_id"], project_id=self.policy["project_id"],
                         issue_id=p["issue_id"], slot_id=p["slot_id"], target_revision=2, registration_id=uid(1))
        self.sup = s.Supervisor(self.policy, self.site)
        self.execution = dict(self.site, run_id=uid(2), comment_id=uid(3))
        self.actor = {k:self.site[k+"_id"] for k in ("workspace", "project", "issue")}
        self.guard = Mock()
        self.guard.resolve.return_value = (self.actor, None, [])
        self.enterContext(patch.dict(sys.modules, guard_writer=self.guard))

    def test_missing_or_foreign_local_identity_precedes_external_ticket(self):
        fetch = Mock()
        self.guard.resolve.side_effect = PermissionError()
        with self.assertRaises(PermissionError):
            self.sup.submit(self.execution, fetch)
        self.guard.resolve.side_effect = None
        self.actor["project"] = uid(72)
        with self.assertRaises(ValueError):
            self.sup.submit(self.execution, fetch)
        fetch.assert_not_called()
        self.assertEqual(self.sup.slots.checkpoint.stat().st_size, 0)

    def test_old_ticket_cannot_start(self):
        with self.assertRaises(ValueError):
            self.sup.submit(self.execution, lambda:dict(ticket_kind="private_retake"))
        self.guard.resolve.assert_called_once_with("recording.claim")

    def test_pinned_history_has_no_model_or_claim(self):
        d = self.sup.directory
        d.mkdir(parents=True)
        path = d/(self.site["slot_id"]+".wav")
        path.write_bytes(b"fixture")
        job_id = s.action_key(self.site)
        record = dict(execution=self.execution, action_key=job_id)
        evidence = dict(dispatch=sha256(json.dumps(record, sort_keys=True).encode()).hexdigest())
        def write(key, value):
            raw = json.dumps(dict(value, api_action=job_id, run_id=uid(2))).encode()
            (d/(("run" if key=="terminal" else key)+".json")).write_bytes(raw)
            evidence[key] = sha256(raw).hexdigest()
        write("request",dict(source_slot=dict(id=self.site["slot_id"]),output=str(path)))
        write("terminal",dict(request_sha256=evidence["request"],job=dict(pid=15,finished_utc="done",
                             actual_exit_code=0,own_job_active_processes_after=0)))
        write("wave",dict(path=str(path),bytes=7,sha256=sha256(b"fixture").hexdigest()))
        self.sup.evidence = {d.relative_to(self.sup.root).as_posix():evidence}
        fetch = Mock()
        with patch.object(self.sup.slots,"lookup_execution",return_value=dict(record,job_id=job_id,status="existing")):
            self.assertEqual(self.sup.submit(self.execution, fetch)["status"],"complete")
            path.write_bytes(b"changed")
            self.assertEqual(self.sup.submit(self.execution, fetch)["status"],"reconcile")
        fetch.assert_not_called()
        self.guard.resolve.assert_not_called()

    def test_worker_rechecks_before_managed_effect(self):
        record = dict(execution=self.execution, ticket=dict(window={}),job_id=None)
        job = SimpleNamespace(worker=lambda slot, check_current:check_current())
        with (patch.dict(os.environ,{s.NONCE:"fixture"}),
              patch.object(self.sup.slots,"lookup_execution",return_value=record),
              patch.object(self.sup,"job_context",return_value=(None,job)),
              patch.object(s,"verified",return_value=b"{}"),
              patch.object(s.managed,"checked_ticket") as checked,
              patch.object(s,"check_window", side_effect=ValueError) as window):
            with self.assertRaises(ValueError):
                self.sup.worker()
            checked.assert_called_once_with({},self.site,record["ticket"])
            window.assert_called_once_with({},uid(2))
        self.guard.resolve.assert_called_once_with("recording.rework")

    def test_job_replaces_old_instruction_and_dispatch(self):
        slot = self.site["slot_id"]
        sample = dict(source_slot=dict(id=slot),source_evidence="source",spoken_text="sample",text_utf8_bytes=6,
                      preset="voice",preset_voice_dialect="dialect",language="Chinese",identity_note="role",
                      seed=1,generation={},phrases=[],issue_id=self.site["issue_id"],episode="11-10",
                      text_version="v2",source_sha256="a"*64,freeze_sha256="b"*64,first_pieces_sha256="c"*64,
                      instruct="old", dispatch={"old":True})
        ticket = dict(self.site, ticket_kind="managed_speed_renewal",artifact_version="candidate",registration_revision=2,window={},scope={})
        request = dict(self.site, text="sample",voice_reference="v",adjustment="new",grant_id=uid(11),segment=0)
        record = dict(request, execution=self.execution, ticket=ticket,action_key=s.action_key(self.site))
        with patch.object(s.managed,"checked_ticket",return_value={"voices":{ticket["ticket_kind"]:"v"}}), \
                patch.object(s,"slot_request",return_value=request),patch.object(self.sup,"sample",return_value=sample), \
                patch.object(managed_voice,"load_context",return_value=SimpleNamespace()):
            ctx, job = self.sup.job_context(record)
            self.assertEqual(ctx.units[slot]["instruct"], "new")
            self.assertNotIn("dispatch",ctx.units[slot])
            self.assertEqual(job.operation,"recording.rework")
            self.assertIs(job.ticket,ticket)
            self.assertEqual(job.claim_subject,s.claim_subject(ticket, request))
            self.assertEqual(job.extra["dispatch"]["run_id"],uid(2))
            self.assertEqual(job.extra["schema"],"fanren.speed-supervised-slot.v2")


if __name__ == "__main__":
    unittest.main()
