"""Synthetic continuation only. Never open a real model, window or task."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
from uuid import uuid4

from decision_loop import audio


def uid():
    return str(uuid4())


class Audio(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory()))
        self.guard=Mock(plan={"scope":"production"})
        self.execution=uid()
        self.data={k:uid() for k in audio.CLAIM_FIELDS | {"issue","slot","release","dispatch","window","owner_run"}}
        self.parent=self.guard.for_claim.return_value
        self.guard.operation.side_effect=lambda action,*args: self.parent.execution if action=="recording.claim" else self.execution
        self.parent.execution=self.data["claim_execution"]
        self.cast=c=Mock(recording_action="recording.produce",slot=self.data["slot"],claim=self.root)
        c.binding=dict(issue_id=self.data["issue"],project_id=uid())
        c.profiles=dict(owner=uid())
        c.execution=dict(run_id=self.data["owner_run"],window_id=self.data["window"],dispatch_id=self.data["dispatch"])
        role=Mock()
        role.Cast.return_value=c
        first=Mock()
        first.binding.return_value=c.binding
        entry=Mock(HERE=self.root)
        entry.file.return_value=b"{}"
        self.load=audio.modules;self.enterContext(patch.object(audio,"modules",return_value=(entry,first,role)))
        self.live=self.enterContext(patch.object(audio,"live",return_value=dict(id=self.data["window"])))
        self.task=uid()
        self.guard.resolve.return_value=({"task":self.task},"fixture",[dict(id="production")])
        self.guard.receipt.return_value={"status":"not_registered"}
        self.parent.receipt.return_value={"status":"not_registered"}

    def take(self):
        return audio.Take(self.cast.recording_action,self.data,self.execution,self.guard)

    def test_paired_execution_and_recovery(self):
        for action in ("recording.produce","recording.rework"):
            self.cast.recording_action=action
            take=self.take()
            ticket=take.ticket()
            job=Mock(operation=action)
            take.verify_job(self.cast,job)
            self.parent.run_protected.side_effect=lambda name,subject,write:write()
            spent=Mock()
            take.reserve(self.cast,spent)
            spent.assert_called_once()
            job.preflight.return_value=(None,dict(task=self.task),None,dict(id="production"),None,self.execution)
            check=Mock()
            audio.worker_check(self.cast,job,ticket,check)
            check.assert_called_once_with(action,"production",self.execution)
            self.cast.observed.return_value=dict(status="complete",run_id=self.data["owner_run"],
                job=dict(actual_exit_code=0,own_job_active_processes_after=0),
                request_sha256="a"*64,terminal_sha256="b"*64,wav_sha256="c"*64)
            (self.root/"attempt.json").write_text(json.dumps(dict(ticket=ticket)))
            self.parent.receipt.return_value=dict(status="writer_returned",execution=self.parent.execution,task=self.task)
            self.assertEqual(take.reconcile(),audio.reconcile(action,self.data,self.execution,self.guard))
            with self.assertRaises(PermissionError):
                take.verify_job(self.cast,job)
            self.parent.receipt.return_value=dict(status="not_registered")

    def test_refuse_binding_and_window_drift(self):
        for change in (dict(claim_execution=uid()),dict(extra="unsafe")):
            with self.assertRaises(PermissionError):
                audio.Take("recording.produce",self.data|change,self.execution,self.guard)
        with self.assertRaises(PermissionError):
            audio.Take("recording.rework",self.data,self.execution,self.guard)
        take=self.take()
        ticket=take.ticket()
        self.live.return_value=dict(id=uid())
        with self.assertRaises(PermissionError):
            audio.worker_check(self.cast,Mock(),ticket,Mock())
        self.parent.run_protected.assert_not_called()

    def test_no_ssh_access(self):
        with patch.dict(audio.os.environ,SSH_CONNECTION="remote"), self.assertRaises(PermissionError):
            self.load("a"*64)

    def test_worker_identity_and_post_consume(self):
        from decision_loop import cross, runtime
        import sys
        native=Mock(env={"MULTICA_TASK_ENV_FILE":"fixture","MULTICA_TASK_ID":self.task})
        actor=dict(task=self.task,issue=uid())
        cli=Mock()
        cli.native_identity.return_value=self.task,"fixture-token"
        cli.resolve.return_value=actor,None,[]
        plan=dict(action="recording.rework",scope="fixture",intent=self.execution)
        receipt=dict(task=self.task,scope="fixture",action=plan["action"],execution=self.execution,status="committed")
        cli.request.return_value=receipt
        with patch.dict(sys.modules,guard_writer=cli,reply_client=Mock()),patch.object(runtime,"resolve"), \
             patch.object(cross,"checked_dispatch",return_value=(None,plan,None,"committed")):
            runtime.attach_task(native)
            self.assertEqual(native.env["MULTICA_TOKEN"],"fixture-token")
            cross.recheck_child(plan["action"],"fixture",self.execution)
            receipt["task"]=uid()
            with self.assertRaises(ValueError):
                cross.recheck_child(plan["action"],"fixture",self.execution)
