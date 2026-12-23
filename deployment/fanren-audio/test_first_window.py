"""No host, service, actual credentials or live windows."""
import os
from unittest import TestCase,skipUnless
from unittest.mock import Mock,patch

import first_window as engine
import role_window as w
import test_role_window as f
from test_role_window import uid


@skipUnless(os.name=="posix","designated POSIX scheduler")
class Handoff(TestCase):
    def setUp(self):
        self.native=f.RoleWindowTest()
        self.native.setUp()
        self.addCleanup(self.native.doCleanups)
        self.coords=dict(self.native.binding,issue_id=w.FIRST_ISSUE,grant_id=uid(72),
                         freeze_sha256="a"*64,binding_sha256="b"*64)
        self.native.binding=self.coords
        self.current=dict(trigger_comment_id=None,kind="direct")
        self.relay=Mock(side_effect=lambda req:self.native.post(req["schedule"],req["parent"],
                                                               req["content"],req["operation"]))
        self.valid=Mock(return_value=True)
        self.allow=Mock(return_value=True)

    def read(self,*a):
        if a==("issue","comment","list",w.FIRST_ISSUE,"--full"):
            return self.proof
        if "--roots-only" in a:
            return [dict(self.native.rows[0],reply_count=len(self.native.rows)-1)]
        rows=self.native.read(*a)
        if "--active" in a:
            rows[0].update(self.current)
        return rows

    def send(self,result=None):
        coords=self.coords if result is None else dict(self.coords,window_id=result["window_id"])
        return engine.exchange(self.read,self.relay,coords,runtime=uid(8),authorize=self.allow,
                               supervisor=self.valid,result=result)

    def finish(self,grant):
        return dict(self.coords,status="complete",window_id=grant["window_id"],
                    job=dict(pid=14,actual_exit_code=0,own_job_active_processes_after=0),
                    wav_sha256="f"*64,terminal_sha256="b"*64)

    def recover(self):
        return engine.recover(self.read,self.coords,supervisor=self.valid)

    def failed_attempt(self):
        self.coords["slot_id"]="T001_000_089"
        ident=self.send()["window_id"]
        self.native.clock+=w.WINDOW
        self.proof=[self.native.comment(i,None,"confirmed",issue_id=w.FIRST_ISSUE) for i in w.FAILED_REFS]
        data=[[q["id"],q["author_id"],q["source_task_id"],w.sha256(b"confirmed").hexdigest()] for q in self.proof]
        digest=w.sha256(engine.json.dumps(data,separators=(",",":")).encode()).hexdigest()
        self.enterContext(patch.multiple(w,FAILED_OWNER=self.coords["owner_id"],
            FAILED_WINDOW=ident,FAILED_PROOF=digest,
            FAILED_GRANT_SHA=w.sha256(self.native.rows[-1]["content"].encode()).hexdigest()))
        def post(req):
            self.native.rows.append(self.native.comment(uid(311),req["parent"],req["content"],
                author_type="member",author_id=w.FAILED_MEMBER,source_task_id=None))
            if self.native.lost:
                raise TimeoutError("ack lost")
            return uid(311)
        self.operator=Mock(side_effect=post)

    def settle(self):
        return engine.settle_failed_plan(self.read,self.operator,self.coords,
            supervisor=self.valid,progress=None,recheck=self.allow)

    def test_failed_plan_lost_ack_and_archive(self):
        self.failed_attempt()
        self.native.lost=True
        with self.assertRaises(TimeoutError):
            self.settle()
        self.assertEqual(self.recover()["status"],"failed_plan")
        self.assertEqual(self.settle()["failure_id"],uid(311))
        self.operator.assert_called_once()
        pending,closed=engine._paths(self.coords)
        self.assertFalse(pending.exists())
        self.assertFalse((closed/"return.json").exists())
        self.assertTrue((closed/"failure.json").exists())
        self.native.rows.append(dict(self.native.rows[-1],id=uid(312)))
        with self.assertRaises(ValueError):
            self.recover()

    def test_failed_plan_requires_exact_clearance(self):
        self.failed_attempt()
        self.allow.return_value=False
        with self.assertRaises(ValueError):
            self.settle()
        self.allow.return_value=True
        with patch.dict(self.proof[1],content="changed"),self.assertRaises(ValueError):
            self.settle()
        for change in (dict(FAILED_WINDOW=uid(155)),dict(FAILED_GRANT_SHA="0"*64),dict(FAILED_PROOF="")):
            with patch.multiple(w,**change),self.assertRaises(ValueError):
                self.settle()
        self.operator.assert_not_called()
        self.assertEqual(self.settle()["status"],"failed_plan")
        row=self.native.rows[-1]
        for change in (dict(author_id=uid(71)),dict(parent_id=w.ROOT),dict(revision=2),
                       dict(content=row["content"]+"!"),dict(source_task_id=uid(9))):
            with patch.dict(row,change),self.assertRaises(ValueError):
                self.recover()

    def test_failed_plan_no_receipt_never_reposts(self):
        self.failed_attempt()
        self.operator.side_effect=TimeoutError("no ack")
        with self.assertRaises(TimeoutError):
            self.settle()
        with self.assertRaises(ValueError):
            self.settle()
        self.operator.assert_called_once()
        self.assertTrue(engine._paths(self.coords)[0].exists())

    def test_planning_only_needs_its_own_proof(self):
        self.coords["slot_id"]="T001_000_089"
        window=self.send()["window_id"]
        result=dict(status="planned",window_id=window,supervisor_sha256="a"*64,
                    **{k:self.coords[k] for k in ("slot_id","registration_id","run_id")})
        with self.assertRaises(ValueError):
            self.send(dict(result,wav_sha256="f"*64))
        self.valid.return_value=False
        with self.assertRaises(ValueError):
            self.send(result)
        self.assertEqual(self.relay.call_count,1)
        self.valid.return_value=True
        self.assertEqual(self.send(result)["status"],"returned")
        self.valid.return_value=False
        with self.assertRaises(ValueError):
            self.recover()

    def test_lost_ack_blocks_legacy_and_does_not_repeat(self):
        self.native.lost=True
        with self.assertRaises(TimeoutError):
            self.send()
        with self.assertRaises(ValueError):
            self.send()
        with self.assertRaises(ValueError):
            w.open_window(self.read,self.native.post,dict(self.coords,owner_id=uid(87)))
        result=self.finish(self.recover())
        with self.assertRaises(TimeoutError):
            self.send(result)
        self.assertEqual(self.recover()["status"],"returned")
        self.assertEqual(self.recover()["status"],"returned")
        self.assertEqual(self.relay.call_count,2)
        with self.assertRaises(ValueError):
            self.send()

    def test_untrusted_or_wrong_identity_blocks(self):
        for change in (dict(kind="event"),dict(trigger_comment_id=uid(84)),dict(runtime_id=uid(32)),
                       dict(status="completed"),dict(agent_id=uid(39))):
            with patch.dict(self.current,change), self.assertRaises(ValueError):
                self.send()
        self.allow.return_value=False
        with self.assertRaises(ValueError):
            self.send()
        self.assertFalse(self.relay.called)

    def test_other_owner_not_ignored(self):
        self.native.historical(managed=True)
        self.native.rows[-1]["author_id"]=uid(30)
        with self.assertRaises(ValueError):
            self.send()
        self.assertFalse(self.relay.called)

    def test_no_supervisor_no_return(self):
        result=self.finish(self.send())
        self.valid.return_value=False
        with self.assertRaises(ValueError):
            self.send(result)
        self.assertEqual(self.relay.call_count,1)
        self.valid.return_value=True
        self.assertEqual(self.send(result)["status"],"returned")

    def test_unseen_or_forged_ack_never_resends(self):
        self.relay.side_effect=lambda _:uid(66)
        with self.assertRaises(ValueError):
            self.send()
        with self.assertRaises(ValueError):
            self.recover()
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.relay.call_count,1)

    def test_altered_or_ambiguous_return_does_not_clear_marker(self):
        result=self.finish(self.send())
        self.native.lost=True
        with self.assertRaises(TimeoutError):
            self.send(result)
        with patch.dict(self.native.rows[-1],source_task_id=uid(60)),self.assertRaises(ValueError):
            self.recover()
        self.assertTrue(w.LOCK.with_suffix(".handoff").is_dir())
        with patch.dict(self.coords,freeze_sha256="c"*64),self.assertRaises(ValueError):
            self.recover()
        self.assertEqual(self.recover()["status"],"returned")
        self.assertFalse(w.LOCK.with_suffix(".handoff").exists())

    def test_old_unseen_grant_blocks_new_and_old_until_original_return(self):
        old=dict(self.coords,issue_id=uid(33),owner_id=uid(34),run_id=uid(35))
        calls=[]
        def lost(*args):
            calls.append(args)
            raise TimeoutError
        with self.assertRaises(TimeoutError):
            w.open_window(self.read,lost,old)
        for binding in (old,dict(old,owner_id=uid(78))):
            with self.assertRaises(ValueError):
                w.open_window(self.read,lost,binding)
        with self.assertRaises(ValueError):
            self.send()
        self.assertFalse(self.relay.called)
        self.assertEqual(len(calls),1)
        self.native.rows.append(self.native.comment(uid(91),w.ROOT,calls[0][2],
            author_id=old["owner_id"],source_task_id=old["run_id"]))
        self.assertEqual(w.open_window(self.read,lost,old)["id"],uid(91))
        bound=dict(old,window_id=uid(91))
        with self.assertRaises(TimeoutError):
            w.return_window(self.read,lost,bound,dict(status="unclaimed"))
        with self.assertRaises(ValueError):
            self.send()
        with self.assertRaises(ValueError):
            w.return_window(self.read,lost,bound,dict(status="unclaimed"))
        self.assertEqual(len(calls),2)
        self.native.rows.append(self.native.comment(uid(92),uid(91),calls[1][2],
            author_id=old["owner_id"],source_task_id=old["run_id"]))
        self.assertEqual(w.return_window(self.read,lost,bound,dict(status="unclaimed")),uid(92))
        self.assertEqual(self.send()["status"],"observed")

    def test_legacy_and_native_race_while_post_unconfirmed(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        start=Barrier(2)
        old=dict(self.coords,issue_id=uid(33),owner_id=uid(34),run_id=uid(35))
        lost=Mock(side_effect=TimeoutError)
        self.relay.side_effect=TimeoutError
        def attempt(legacy):
            start.wait(5)
            try:
                w.open_window(self.read,lost,old) if legacy else self.send()
            except (TimeoutError,ValueError):
                return
            self.fail("unconfirmed handoff")
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(attempt,[True,False]))
        self.assertEqual(lost.call_count+self.relay.call_count,1)
        self.assertTrue(w.LOCK.with_suffix(".handoff").exists())

    def test_legacy_scan_blocks_other_owner(self):
        old=dict(self.coords,issue_id=uid(33),owner_id=uid(34),run_id=uid(35))
        self.native.historical(managed=True)
        with self.assertRaisesRegex(ValueError,"another owner"):
            w.open_window(self.read,self.native.post,old)
        self.assertFalse(self.native.posts)

    def test_ended_run_cannot_return(self):
        grant=self.send()
        self.current["status"]="completed"
        with self.assertRaises(ValueError):
            self.send(self.finish(grant))
        self.assertEqual(self.relay.call_count,1)
        self.assertTrue(w.LOCK.with_suffix(".handoff").exists())

    def index(self):
        from first_episode import digest
        rows=self.native.rows
        items=sorted(f'{r["id"]}:{r["parent_id"] or ""}:{r["revision"]}:{digest(r["content"].encode())}' for r in rows)
        return dict(total=len(rows)+2,progress=2,unsafe=0,visible_sha256=digest(",".join(items).encode()))

    def observe(self,index):
        import first_readiness as ready
        def read(*args):
            if "--roots-only" in args:
                return [dict(self.native.rows[0],reply_count=len(self.native.rows)+1,content_truncated=True)]
            return self.read(*args)
        spec=dict(self.coords,writer=self.coords["owner_id"])
        with patch.object(ready.first_guard,"schedule_index",return_value=index):
            return ready.checked_schedule(spec,read)

    def test_operator_view_requires_complete_same_version(self):
        index=self.index()
        result=self.observe(index)
        self.assertEqual((result["progress"],result["unreturned"],result["handoff"]),(2,0,"none_seen"))
        self.assertFalse(result["window_verified"] or result["execution_permitted"])
        for change in (dict(unsafe=1),dict(progress=1),dict(total=4)):
            with self.assertRaises(ValueError):
                self.observe(dict(index,**change))
        for change in (dict(restricted=True),dict(content="replacement"),dict(revoked=True)):
            with patch.dict(self.native.rows[0],change),self.assertRaises(ValueError):
                self.observe(index)
        self.relay.assert_not_called()

    def test_existing_receipt_readback_never_settles_or_resends(self):
        import first_bridge
        grant=self.send()
        observation=self.observe(self.index())
        self.assertEqual(observation["target_unreturned"],1)
        self.assertEqual(observation["original"],grant)
        row=self.native.rows[-1]
        with patch.dict(row,content="another title "+row["content"]),self.assertRaises(ValueError):
            self.observe(self.index())
        self.native.lost=True
        with self.assertRaises(TimeoutError):
            self.send(self.finish(grant))
        with self.assertRaises(ValueError):
            self.observe(self.index())
        with patch.object(first_bridge,"sources",return_value=dict(supervisor=self.valid)):
            self.assertEqual(self.observe(self.index())["original"]["status"],"returned")
        self.assertTrue(engine._paths(self.coords)[0].is_dir())
        self.assertEqual(self.relay.call_count,2)

    def test_inventory_includes_other_owners(self):
        self.send()
        row=self.native.rows[-1]
        self.native.rows.append(dict(row,id=uid(933),author_id=uid(933)))
        with self.assertRaises(ValueError):
            self.observe(self.index())
        self.native.rows.pop()
        with patch.dict(row,author_id=uid(933)),self.assertRaises(ValueError):
            self.observe(self.index())
