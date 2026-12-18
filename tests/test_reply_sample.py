from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from decision_loop import sample


class ReplySample(unittest.TestCase):
    def setUp(self):
        deployment = Path(__file__).resolve().parents[1]/"deployment"
        with patch.object(sys,"path",[str(deployment/"fanren-audio"), str(deployment), *sys.path]):
            import role_adopt as writer
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.release = self.root/"production"/("a"*64)
        self.release.mkdir(parents=True)
        (self.release.parent/".lock").touch()
        (self.release.parent/"active").write_text(self.release.name)
        (self.root/"audio-speed-bridge").mkdir()
        (self.root/"audio-speed-bridge/audio-speed-bridge.json").write_bytes(
            writer.encode(dict(owner_id="lead", workspace_id="w", project_id="p")))
        issue, signed, self.execution = [str(uuid4()) for _ in range(3)]
        self.inputs = dict(issue=issue,owner_comment=signed,release=self.release.name)
        self.proof = dict(issue_id=issue,owner_comment=signed,owner_attachment="signed",
                          choice=dict(selections=["slot"]),receipt_sha256="b"*64)
        self.guard = Mock()
        self.guard.operation.return_value = self.execution
        self.guard.run_delegated.side_effect = lambda action,subject,nonce,commit:commit("signature","run")
        self.enterContext(patch.object(sample,"ROOT",self.root))
        self.enterContext(patch.object(sample,"_load",return_value=(writer,self.release)))
        self.enterContext(patch.object(writer,"scopes",return_value=dict(
            owner="lead",workspace_id="w",project_id="p",episodes={issue:{}})))
        self.enterContext(patch.object(writer,"Owner",return_value=SimpleNamespace(run="run")))
        self.enterContext(patch.object(writer,"owner_evidence",return_value=(self.proof,b"doc",b"bundle")))
        self.sign=self.enterContext(patch.object(writer,"sign"))
        self.published = False

        def send(bridge, card, mode, payload, recheck, *, delegated):
            if mode=="adopt-role":
                def commit(signature, run):
                    self.assertEqual(run,recheck())
                    self.assertEqual(signature,"signature")
                    self.published = True
                    raise TimeoutError()
                subject=dict(resource=issue,issue_id=issue,operation_id=signed,
                             version=writer.digest(writer.encode(self.proof)),receipt_sha256="b"*64)
                return delegated("sample.adopt",subject,"nonce",commit)
            return dict(receipt=signed, issue_id=issue,selections=["slot"],index_sha256="c"*64,
                        internal_only=True,status="already_applied" if self.published else "preview")
        self.enterContext(patch.object(writer,"submit",side_effect=send))

    def test_lost_response_and_recovery(self):
        args=self.inputs,self.execution,self.guard
        self.assertIsNone(sample.reconcile(*args))
        self.assertEqual(sample.execute(*args),"c"*64)
        self.assertEqual(sample.reconcile(*args),"c"*64)
        self.assertEqual(sample.execute(*args),"c"*64)
        self.guard.run_delegated.assert_called_once()
        self.sign.assert_not_called()

    def test_mismatch_and_unsigned(self):
        with self.assertRaises(ValueError):
            sample.execute(self.inputs,str(uuid4()),self.guard)
        self.proof["owner_attachment"]=None
        with self.assertRaises(ValueError):
            sample.execute(self.inputs,self.execution,self.guard)
        self.sign.assert_not_called()
        self.guard.run_delegated.assert_not_called()
