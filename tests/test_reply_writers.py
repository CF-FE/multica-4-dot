"""Isolated native and Guard fixtures, actual business writers and durable reads."""
from hashlib import sha256
from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from decision_loop import writers

ROOT = Path(__file__).resolve().parents[1]


class WriterTests(unittest.TestCase):
    def fixture(self, path, name):
        self.enterContext(patch.object(sys, "path", [str(path.parent),*sys.path]))
        case = runpy.run_path(str(path))[name]()
        self.addCleanup(case.doCleanups)
        case.setUp()
        return case

    def test_freeze(self):
        case = self.fixture(ROOT/"deployment/fanren-audio/test_freeze_script.py","Freeze")
        writer = case.setUp.__globals__["f"]
        self.enterContext(patch.object(writers,"_load",return_value=vars(writer)))
        args = ("artifact.freeze", dict(zip(("parent","attachment","sha","version"),case.args)),
                case.execution,writer.guard)
        with self.assertRaises(PermissionError):
            writers.reconcile(*args)
        with self.assertRaises(PermissionError):
            writers.execute(args[0],args[1],str(uuid4()),writer.guard)
        proof = writers.execute(*args)
        self.assertEqual(proof,writers.reconcile(*args))
        self.assertEqual(len(case.writes),1)
        case.rows[-1]["revision"] = 2
        with self.assertRaises(PermissionError):
            writers.reconcile(*args)

    def test_cover(self):
        case = self.fixture(ROOT/"deployment/fanren-cover/test_cover_index.py","Index")
        writer = case.setUp.__globals__["writer"]
        self.enterContext(patch.object(writers,"_load",return_value=vars(writer)))
        args = ("cover.adopt",dict(zip(("episode","version","comment","asset"),case.args),previous_index=None),
                case.rule["executions"][0],case.guard)
        with self.assertRaises(PermissionError):
            writers.reconcile(*args)
        self.assertFalse(case.path.exists())
        proof = writers.execute(*args)
        self.assertEqual(proof,writers.reconcile(*args))
        case.guard.run_attested.assert_called_once()
        case.path.write_bytes(b"{}")
        with self.assertRaises(PermissionError):
            writers.reconcile(*args)

    def test_episode(self):
        path = ROOT.parent/"fanren-work/tests/test_episode_delivery.py"
        if not path.is_file():
            self.skipTest("requires sibling episode workflow")
        case = self.fixture(path,"EpisodeDeliveryTests")
        coords = dict(workspace_id="w",project_id="p",issue_id="i")
        case.request.update(deliverable_kind="episode_delivery",multica=coords)
        case.collect(case.manifest(case.initialize()["action"]["id"]))
        raw = case.json_bytes(case.decision())
        sha = sha256(raw).hexdigest()
        case.state.with_name(case.state.name+".owner-"+sha+".json").write_bytes(raw)
        self.enterContext(patch.dict(writers.WRITERS,{"episode.accept":case.repo/"workflows/episode-delivery/workflow.py"}))
        guard = Mock()
        guard.operation.return_value = str(uuid4())
        guard.run_protected.side_effect = lambda action,subject,effect: effect()
        args = ("episode.accept",dict(state=str(case.state),evidence="sha256:"+sha),guard.operation.return_value,guard)
        with self.assertRaises(PermissionError):
            writers.execute(args[0],args[1],str(uuid4()),guard)
        guard.run_protected.assert_not_called()
        proof = writers.execute(*args)
        self.assertEqual(proof,writers.reconcile(*args))
        guard.run_protected.assert_called_once()
        (case.root/"qa-result.txt").write_bytes(b"changed")
        with self.assertRaises((ValueError,PermissionError)):
            writers.reconcile(*args)

    def test_no_dynamic_commands(self):
        for action in ("media.publish","__import__","recording.batch"):
            with self.assertRaises(PermissionError):
                writers.execute(action,{},str(uuid4()),Mock())
