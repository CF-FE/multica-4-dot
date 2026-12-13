from hashlib import sha256
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from production_cycle.selection import continue_signed, derivative_review


class SignedTest(TestCase):
    def setUp(self):
        self.proof = dict(issue_id="i",owner_comment="receipt",choice=dict(selections={"asset":"sha"}))
        self.plan = dict(issue_id="i",receipt="receipt",selections={"asset":"sha"},
                         index_sha256="index",status="preview")
        self.committed = dict(self.plan,status="already_applied")

    def test_replay_and_lost_ack(self):
        inspect = Mock(side_effect=[self.plan,self.committed,self.committed])
        apply = Mock(side_effect=TimeoutError)
        for _ in range(2):
            self.assertEqual(continue_signed(self.proof,inspect,apply),self.committed)
        apply.assert_called_once()

    def test_unknown_is_not_a_retry(self):
        apply = Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):
            continue_signed(self.proof,lambda:self.plan,apply)
        apply.assert_called_once()

    def test_drift_before_or_after_apply(self):
        apply = Mock(return_value=dict(self.plan,status="applied",index_sha256="other"))
        for bad in (dict(receipt="other"),dict(issue_id="foreign"),dict(selections={}),dict(status="missing")):
            with self.assertRaises(ValueError):
                continue_signed(self.proof,lambda:dict(self.plan,**bad),apply)
        apply.assert_not_called()
        with self.assertRaises(ValueError):
            continue_signed(self.proof,lambda:self.plan,apply)

    def test_only_independent_completed_review_under_original_package(self):
        package, trigger, reply, task = [str(uuid4()) for _ in range(4)]
        meta = dict(type="comment",issue_id="i",revision=1,created_at="2026-12-13T00:00:00Z")
        request = dict(meta,id=trigger,parent_id=package,author_type="member",author_id="operator",
                       content="[@review](mention://agent/a)")
        row = dict(meta,id=reply,parent_id=trigger,author_type="agent",author_id="a",source_task_id=task,content="ok")
        pin = dict(id=reply,parent_id=trigger,author_type="agent",author_id="a",run_id=task,
                   sha256=sha256(b"ok").hexdigest())
        run = dict(id=task,trigger_comment_id=trigger,agent_id="a",status="completed",issue_id="i",workspace_id="w")
        args = dict(requester="operator",reviewers={"a"},owner="lead",pin=pin,package=package)
        def check(**changes):
            return derivative_review("w","i",{trigger:request,reply:row},[run],**dict(args,**changes))
        self.assertEqual(check(),row)
        for change in (dict(owner="a"),dict(requester="another"),dict(reviewers=set()),dict(package="other")):
            with self.assertRaises(ValueError):
                check(**change)
        for field in ("agent_id","workspace_id","issue_id","status","trigger_comment_id"):
            with self.assertRaises(ValueError):
                from unittest.mock import patch
                with patch.dict(run,{field:"other"}):
                    check()
        row["revision"]=2
        with self.assertRaises(ValueError):
            check()
