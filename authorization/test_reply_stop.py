"""Only the disposable source-binding database. Never touches production."""
import os
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_native_sources as fixture
from test_native_sources import digest, uid, sql


@unittest.skipUnless(os.getenv("GUARD_SYNTHETIC")=="1","isolated database only")
class Stop(unittest.TestCase):
    setUp = fixture.Enrollment.setUp
    call = fixture.Enrollment.call
    bind = fixture.Enrollment.bind
    review = fixture.Enrollment.review
    prepare = fixture.Enrollment.prepare
    prepare_request = fixture.Enrollment.prepare_request

    def answer(self, text, parent):
        answer = uid()
        sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,parent_id,content)
                 VALUES('{answer}','{self.ws}','{self.card}','member','{self.owner}','{parent}','{text}')""")
        return answer

    def receipt(self, answer):
        return self.call(dict(mode="stop_receipt",task=self.task,answer_id=answer))

    def test_scope_isolation(self):
        self.bind()
        other_q=uid()
        other=dict(self.payload,candidate="b"*64,purpose="other")
        sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,created_at,updated_at)
            VALUES ('{other_q}','{self.ws}','{self.card}','agent','{self.agent}',$q${fixture.question(other)}$q$,
                    '{self.task}',now()-interval '2 minutes',now()-interval '2 minutes')""")
        self.answer("同意",other_q)
        req=dict(self.request,candidate=other["candidate"],purpose=other["purpose"])
        self.assertEqual(self.call(req)["status"],"bound")
        self.assertEqual(self.receipt(self.answer("取消之前的授权",self.aid))["scope"],self.key)
        self.assertEqual(self.call(req)["status"],"unchanged")
        self.assertEqual(self.bind()["status"],"blocked")

    def test_unrelated_and_duplicate(self):
        bound = self.bind()
        pending = self.prepare(self.prepare_request(self.review(bound["review_digest"])))
        self.assertIsNone(self.receipt(self.answer("不要撤销", self.aid)))
        self.assertIsNone(self.receipt(self.answer("拒绝", self.aid)))
        self.assertEqual(self.receipt(self.answer("暂停", self.aid))["status"], "paused")
        aid = self.answer("取消之前的授权", self.aid)
        receipt = self.receipt(aid)
        self.assertEqual(receipt["status"], "revoked")
        self.assertEqual(receipt["scope"], self.key)
        self.assertEqual(receipt["committed"], 0)
        self.assertIsInstance(receipt["receipt"], int)
        self.assertEqual(receipt, self.receipt(self.answer("撤销", self.qid)))
        sql(f"UPDATE comment SET content='可以',revision=2 WHERE id='{aid}'")
        self.assertEqual(receipt, self.receipt(aid))
        self.assertEqual(self.call(pending)["result"], "blocked")


if __name__ == "__main__":
    unittest.main()
