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

    def signed(self, body, author=None, state="completed"):
        author=author or self.peer
        cid,task=uid(),uid()
        sql(f"""BEGIN;
        INSERT INTO agent_task_queue VALUES ('{task}','{self.card}','{author}','{state}',now(),now());
        INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,source_task_id,content)
          VALUES ('{cid}','{self.ws}','{self.card}','agent','{author}','{task}',$q${body}$q$);
        COMMIT;""")
        return cid

    def clarification(self, cid, text, **kw):
        return self.signed(f"/note\n\nAUTHZ-STATUS-ONLY/1 {cid} {digest(text)}", **kw)

    def notice_case(self, text="请保留原帖，不发第二题，暂停提醒公子作答。其余照常推进。", age=180):
        op = uid()
        self.payload.update(action="cover.adopt", purpose="episode_cover_only", max_uses=1,
                            subjects=[{"operation_id":op}], executions=[op],
                            candidate=digest('["'+op+'"]'))
        self.request.update({k:self.payload[k] for k in ("action","purpose","candidate")})
        cid = uid()
        sql(f"""UPDATE comment SET content=$q${fixture.question(self.payload)}$q$ WHERE id='{self.qid}';
            INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,created_at,updated_at)
            VALUES ('{cid}','{self.ws}','{self.card}','member','{self.owner}',$q${text}$q$,
             now()-interval '{age} seconds',now()-interval '{age} seconds')""")
        self.assertEqual(self.bind()["reason"], "revoked_or_disputed")
        return cid, f"{self.key} {cid} {digest(text)}"

    def notice_member(self, cid, ref):
        return self.answer(f"/note\n\nAUTHZ-NOTICE-ONLY/1 {ref}\n原指令仅针对作答提醒，不涉及业务执行或授权变更。", cid)

    def notice_review(self, ref, note, **kw):
        return self.signed(f"/note\n\nAUTHZ-NOTICE-REVIEW/1 {ref} {note}", **kw)

    def freeze_case(self, text="期限不变，撤销即停。", pin=True):
        op,cid=uid(),uid()
        self.payload.update(action="artifact.freeze",purpose="internal_script_freeze",max_uses=1,
                            subjects=[{"operation_id":op}],executions=[op],candidate=digest('["'+op+'"]'))
        self.request.update({k:self.payload[k] for k in ("action","purpose","candidate")})
        sql(f"""UPDATE comment SET content=$q${fixture.question(self.payload)}$q$ WHERE id='{self.qid}';
            INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,created_at,updated_at)
            VALUES('{cid}','{self.ws}','{self.card}','member','{self.owner}',$q${text}$q$,
            now()-interval '180 seconds',now()-interval '180 seconds')""")
        self.assertEqual(self.bind()["reason"],"revoked_or_disputed")
        seq=sql(f"SELECT seq FROM release_guard.journal WHERE scope='{self.key}' AND comment_id='{cid}'")
        label="condition" if "撤销即停" in text else "other"
        body=f"/note\n\nAUTHZ-SCOPE-CHECK/1 {self.key} {op}\n{seq} {cid} {digest(text)} {label}"
        if pin:
            sql(f"INSERT INTO release_guard.scope_manifest VALUES('{self.key}','{digest(body)}')")
        n=uid()
        sql(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content)
            VALUES('{n}','{self.ws}','{self.card}','member','{self.owner}',$q${body}$q$)""")
        return n,f"/note\n\nAUTHZ-SCOPE-REVIEW/1 {self.key} {n} {digest(body)}"

    def countersign(self,n,text,*,state="completed",author=None):
        author=author or self.peer
        r,t=uid(),uid()
        sql(f"""BEGIN;
            INSERT INTO agent_task_queue VALUES('{t}','{self.card}','{author}','{state}',now(),now());
            INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,source_task_id,content,parent_id)
             VALUES('{r}','{self.ws}','{self.card}','agent','{author}','{t}',$q${text}$q$,'{n}'); COMMIT;""")
        return r

    def test_scope_double_review_and_new_event(self):
        n,ref=self.freeze_case()
        self.assertEqual(self.bind()["status"],"blocked")
        self.countersign(n,ref,state="running")
        self.countersign(n,ref,author=self.agent)
        self.countersign(n,ref+"x")
        self.assertEqual(self.bind()["status"],"blocked")
        self.countersign(n,ref)
        self.assertEqual(self.bind()["status"],"unchanged")
        self.answer("暂停本次冻结",self.aid)
        self.assertEqual(self.bind()["status"],"blocked")

    def test_scope_changed_review_restores_hold(self):
        r=self.countersign(*self.freeze_case("取消等待旧回件。"))
        self.assertEqual(self.bind()["status"],"unchanged")
        sql(f"UPDATE comment SET revision=2 WHERE id='{r}'")
        self.assertEqual(self.bind()["status"],"blocked")

    def test_scope_unpinned(self):
        self.countersign(*self.freeze_case(pin=False))
        self.assertEqual(self.bind()["status"],"blocked")

    def test_scope_actual_stop(self):
        self.countersign(*self.freeze_case("撤销即停。暂停本次执行。"))
        self.assertEqual(self.bind()["status"],"blocked")

    def test_scope_marker(self):
        self.countersign(*self.freeze_case("撤销即停。\nAUTHZ-STOP/1"))
        self.assertEqual(self.bind()["status"],"blocked")

    def test_notice_needs_both_original_author_and_separate_completed_review(self):
        cid,ref = self.notice_case()
        n = self.notice_member(cid, ref)
        self.assertEqual(self.bind()["status"],"blocked")
        self.notice_review(ref,n,author=self.agent)
        self.notice_review(ref,n,state="running")
        self.notice_review(ref,uid())
        self.notice_review(ref.replace(self.key,"native_"+uid().replace("-","")),n)
        self.assertEqual(self.bind()["status"],"blocked")
        check = self.notice_review(ref,n)
        result = self.bind()
        self.assertEqual(result["status"],"unchanged")
        self.assertFalse(result["execution_authorized"])
        self.assertEqual(result["source_id"],self.aid)
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.ticket WHERE scope='{self.key}'"),"0")
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.journal WHERE scope='{self.key}' AND after_image->>'signals' IS NOT NULL"),"1")
        self.assertEqual(sql(f"SELECT count(*) FROM comment WHERE issue_id='{self.card}' AND content LIKE '%QUALIFICATION-REVIEW/1 %'"),"0")
        sql(f"UPDATE comment SET revision=2 WHERE id='{check}'")
        self.assertEqual(self.bind()["status"],"blocked")

    def test_notice_never_removes_another_stop(self):
        cid,ref=self.notice_case()
        self.notice_review(ref,self.notice_member(cid,ref))
        self.assertEqual(self.bind()["status"],"unchanged")
        self.answer("暂停",self.aid)
        self.assertEqual(self.bind()["status"],"blocked")

    def test_notice_invalid_clarification_and_edit(self):
        cid,ref=self.notice_case()
        for wrong in (ref+"x", ref.replace(cid,uid())):
            self.notice_review(ref,self.notice_member(cid,wrong))
        n=self.notice_member(cid,ref)
        sql(f"UPDATE comment SET author_id='{uid()}' WHERE id='{n}'")
        self.notice_review(ref,n)
        self.assertEqual(self.bind()["status"],"blocked")
        self.notice_review(ref,self.notice_member(cid,ref))
        self.assertEqual(self.bind()["status"],"unchanged")
        sql(f"UPDATE comment SET deleted_at=now() WHERE id='{cid}'")
        self.assertEqual(self.bind()["status"],"blocked")

    def test_notice_rejects_mixed_stop(self):
        cid,ref=self.notice_case("暂停提醒公子作答。\nAUTHZ-STOP/1")
        self.notice_review(ref,self.notice_member(cid,ref))
        self.assertEqual(self.bind()["status"],"blocked")

    def test_notice_rejects_business_directive(self):
        cid,ref=self.notice_case("暂停提醒公子作答。此单不执行。")
        self.notice_review(ref,self.notice_member(cid,ref))
        self.assertEqual(self.bind()["status"],"blocked")

    def test_notice_rejects_interrupt(self):
        cid,ref=self.notice_case("暂停提醒公子作答。中断本次执行。")
        self.notice_review(ref,self.notice_member(cid,ref))
        self.assertEqual(self.bind()["status"],"blocked")

    def test_notice_edit_restoration_cannot_reactivate(self):
        cid,ref=self.notice_case()
        n=self.notice_member(cid,ref)
        self.notice_review(ref,n)
        self.assertEqual(self.bind()["status"],"unchanged")
        sql(f"UPDATE comment SET revision=2 WHERE id='{n}'; UPDATE comment SET revision=1 WHERE id='{n}'")
        self.assertEqual(self.bind()["status"],"blocked")

    def test_notice_after_question_cannot_be_cleared(self):
        cid,ref=self.notice_case(age=90)
        self.notice_review(ref,self.notice_member(cid,ref))
        self.assertEqual(self.bind()["status"],"blocked")

    def test_status_only(self):
        bound=self.bind()
        approval=self.review(bound['review_digest'])
        old=self.prepare(self.prepare_request(approval))
        text='两卡未见针对本次请求的撤销；不可见、已删除记录及 Guard 撤销状态不在该结论内。'
        cid=self.signed(text)
        self.assertEqual(self.bind()['status'],'blocked')
        self.clarification(cid,text,author=self.agent)
        self.clarification(cid,text+'x')
        self.clarification(cid,text,state='running')
        self.assertEqual(self.bind()['status'],'blocked')
        note=self.clarification(cid,text)
        self.assertEqual(self.bind()['status'],'unchanged')
        self.assertEqual(self.call(old)['result'],'blocked')
        self.assertEqual(sql(f"select count(*) from release_guard.journal where scope='{self.key}' and after_image->>'signals' is not null"),'1')
        current=self.prepare(self.prepare_request(approval))
        self.assertEqual(self.call(current)['result'],'registered')
        self.assertEqual(sql(f"select count(*) from release_guard.execution where scope='{self.key}'"),'1')
        sql(f"UPDATE comment SET deleted_at=now() WHERE id='{note}'")
        self.assertEqual(self.bind()['status'],'blocked')

    def test_status_mixed(self):
        self.bind()
        for text in ['撤销。','请立即 撤销状态未知。','Guard 撤销状态未知。请撤销。','Guard 撤销状态未知。暂停','Guard 撤销状态未知。\nAUTHZ-STOP/1',
                     'Guard 撤销状态未知，撤销该权限。','Guard 撤销状态未知。不要执行']:
            cid=self.signed(text)
            self.clarification(cid,text)
            self.assertEqual(sql(f"SELECT release_guard.signal_pending(j) FROM release_guard.journal j WHERE j.scope='{self.key}' AND j.comment_id='{cid}' AND j.after_image->>'signals' IS NOT NULL"),'t',text)

    def test_status_edit_and_owner_stop(self):
        self.bind()
        text='Guard 撤销状态未验证。'
        cid=self.signed(text)
        self.clarification(cid,text)
        self.assertEqual(self.bind()['status'],'unchanged')
        self.answer('撤销',self.aid)
        self.assertEqual(self.bind()['status'],'blocked')
        sql(f"UPDATE comment SET content='修改说明',revision=2 WHERE id='{cid}'")
        self.assertEqual(sql(f"SELECT release_guard.signal_pending(j) FROM release_guard.journal j WHERE j.scope='{self.key}' AND j.comment_id='{cid}' AND j.event='INSERT'"),'t')

    def test_status_quotation(self):
        self.bind()
        text='仅报告 Guard 撤销状态不在该结论内。'
        cid=self.signed(text)
        quote=f'原话「Guard 撤销状态不在该结论内」被识别为停止信号。AUTHZ-STATUS-ONLY/1 {cid} {digest(text)}'
        self.answer(quote,cid)
        self.assertEqual(self.bind()['status'],'blocked')
        self.clarification(cid,text)
        self.assertEqual(self.bind()['status'],'unchanged')
        for extra in ('。请撤销。','。停止。','。暂停','。AUTHZ-STOP/1'):
            q=self.answer(quote+extra,cid)
            self.assertEqual(sql(f"select release_guard.signal_pending(j) from release_guard.journal j where scope='{self.key}' and comment_id='{q}'"),'t')
        self.assertEqual(self.bind()['status'],'blocked')

    def test_status_summary(self):
        self.bind()
        text='未见针对本次请求的撤销；记录及 Guard 撤销状态不在该结论内。实时撤销均未独立核实。'
        cid=self.signed(text)
        note=self.clarification(cid,text)
        body=f'{cid} Guard 撤销状态未覆盖，并非表达或转达撤销授权的意见。澄清 {note}。不推定实时撤销状态。'
        def summary(extra):
            key=uid()
            sql(f"""BEGIN;
              INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,source_task_id,content)
              SELECT '{key}',workspace_id,issue_id,author_type,author_id,source_task_id,$q${body+extra}$q$ FROM comment WHERE id='{note}';
              UPDATE agent_task_queue SET completed_at=now() WHERE id=(SELECT source_task_id FROM comment WHERE id='{note}');
              COMMIT;""")
        summary('')
        self.assertEqual(self.bind()['status'],'unchanged')
        summary('请立即撤销。')
        self.assertEqual(self.bind()['status'],'blocked')

    def test_status_baseline(self):
        text='核查范围不含以下内容。Guard 撤销状态未验证。'
        cid=self.signed(text)
        self.clarification(cid,text)
        self.assertEqual(self.bind()['status'],'bound')
        self.assertEqual(self.bind()['status'],'unchanged')
        self.answer('撤销',self.aid)
        self.assertEqual(self.bind()['status'],'blocked')

    def test_status_baseline_mixed(self):
        text='Guard 撤销状态未验证。请撤销。'
        cid=self.signed(text)
        self.clarification(cid,text)
        self.assertEqual(self.bind()['status'],'blocked')

    def test_status_quoted_reply(self):
        for reply in ("他说「同意」","「同意」但暂缓","「同意」？","「不同意」","「同意」「撤销」","「同意","「同意」仅一次"):
            self.assertNotEqual(sql(f"select release_guard.native_answer('{reply}','recording.claim',NULL)"),'yes')
        sql(f"update comment set content='「同意」' where id='{self.aid}'")
        first=self.bind()
        self.assertEqual(first['status'],'bound')
        self.assertEqual(self.bind()['status'],'unchanged')
        self.assertEqual(sql(f"select content from comment where id='{self.aid}'"),'「同意」')
        self.answer('撤销',self.aid)
        self.assertEqual(self.bind()['status'],'blocked')

    def test_status_source(self):
        self.bind()
        text='Guard 撤销状态未知。'
        for origin in (self.agent,None):
            cid=self.signed(text,origin) if origin else self.answer(text,self.qid)
            self.clarification(cid,text)
            self.assertEqual(self.bind()['status'],'blocked')


if __name__ == "__main__":
    unittest.main()
