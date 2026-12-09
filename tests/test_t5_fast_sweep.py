"""Exercise the real job scheduler with separate projects and distinct native leads."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import tempfile
import threading
import unittest

from test_t5_projects import Project, uid
from t5_handoff.observe import digest
from t5_handoff.sweep import sweep


class Scenario:
    def __init__(self, root):
        self.root = Path(root)
        self.directory = self.root / "routing"
        (self.directory / "bindings").mkdir(parents=True)
        (self.directory / "routing.lock").touch()
        self.a = Project("t5-a", uid(41), 1)
        self.b = Project("t5-b", uid(42), 2)
        self.jobs = {p.key: p for p in (self.a, self.b)}
        self.projects = {p.project: p for p in self.jobs.values()}
        for index, p in enumerate(self.jobs.values(), 1):
            p.directory = self.directory
            p.dispatch_id = uid(800+index)
            p.acceptance_id = uid(900+index)
            original_delivery = p.delivery
            def delivery(approval, read=original_delivery, comment_id=p.dispatch_id):
                found = read(approval)
                if found:
                    found["comment_id"] = comment_id
                return found
            p.delivery = delivery
            p.target.update(target_id=uid(500+index), issue_id=uid(600+index))
            p.payload["origin_task_id"] = p.target["issue_id"]
            p.record.update(lead_id=p.target["target_id"], issue_id=p.target["issue_id"],
                            opened_by="multica-agent-"+p.target["target_id"])
            p.comments[0]["issue_id"] = p.target["issue_id"]
        self.calls = Counter()
        self.traces = []
        self.on_send = lambda p: None

    def mail(self, operation, value, *, project_hint=None):
        if operation == "events":
            events = [dict(cursor=n,job_id=p.key,event_type="JOB_PERSISTED",
                           data=dict(payload_hash=digest(p.payload))) for n,p in enumerate(self.jobs.values(),1)]
            return dict(events=events[int(value):], has_more=False, next_cursor=2)
        p = self.jobs[value]
        assert project_hint in (None, p.project)
        self.calls[p.key,"read"] += 1
        return p.mail(operation,value)

    def connect(self, source, key, policy):
        p = self.projects[source.project]
        assert p.key == key
        def call(service, tool, args):
            self.calls[key,tool] += 1
            if tool == "reply_issue_thread":
                assert args["target_id"] == p.record["lead_id"]
                assert args["issue_id"] == p.record["issue_id"]
                self.on_send(p)
                answer = p.call(service,tool,args)
                answer["receipt"]["target_id"] = p.record["lead_id"]
                answer["receipt"]["comment_id"] = p.dispatch_id
                p.comments[-1].update(id=p.dispatch_id,issue_id=p.target["issue_id"],
                    content=p.comments[-1]["content"].replace(uid(5),p.record["lead_id"]))
                return answer
            return p.call(service,tool,args)
        return call

    def sign(self, p):
        p.sign()
        p.comments[-1].update(author_id=p.record["lead_id"],issue_id=p.target["issue_id"])
        p.history[0].update(agent_id=p.record["lead_id"],issue_id=p.target["issue_id"])
        p.comments[-1].update(id=p.acceptance_id,parent_id=p.dispatch_id)
        p.history[0]["trigger_comment_id"]=p.dispatch_id
        p.runs=lambda approval: p.history if approval["signature_id"] == p.acceptance_id else []
        p.history[0]["id"] = uid(701 if p is self.a else 702)

    def run(self, now, delays=(), budget=175):
        return sweep(self.root,{k:p.policy for k,p in self.projects.items()},
                     self.projects.__getitem__, self, self.connect, self.directory, now=now,
                     fast_delays=delays, trace=self.traces.append, budget=budget)


class FastSweep(unittest.TestCase):
    def setUp(self):
        self.case = Scenario(self.enterContext(tempfile.TemporaryDirectory()))

    def test_slow_lead_cannot_block_second_delivery(self):
        c = self.case
        entered, other = threading.Event(), threading.Event()
        def hook(p):
            if p is c.a:
                entered.set()
                self.assertTrue(other.wait(2))
            else:
                self.assertTrue(entered.wait(2))
                other.set()
        c.on_send=hook
        self.assertEqual(c.run(10)["stages"],{"delivered":2})
        self.assertNotEqual(c.a.record["lead_id"],c.b.record["lead_id"])
        c.sign(c.b)
        c.b.lose_mail_ack=True
        self.assertEqual(c.run(311,(0,0))["stages"],{"delivered":1,"matched":1})
        self.assertEqual(c.calls[c.b.key,"publish_result"],1)
        c.sign(c.a)
        self.assertEqual(c.run(612)["stages"],{"matched":2})
        for p in c.jobs.values():
            self.assertEqual((len(p.native_requests),len(p.results)),(1,1))
            body=p.results[0]["result"]
            self.assertEqual(body["accepted_by"],p.record["lead_id"])
            self.assertEqual(body["multica_run_id"],p.history[0]["id"])
            self.assertEqual(body["request_id"],p.approval_id)
            self.assertEqual(body["acceptance_comment_id"],p.acceptance_id)
            self.assertEqual(body["dispatch_comment_id"],p.dispatch_id)
            self.assertEqual(body["handoff_id"],p.sent["request_id"])
        self.assertEqual(c.calls[c.a.key,"get_t5_binding"],3)

    def test_bounded_then_idle_no_recheck(self):
        c=self.case
        c.run(100,(0,0))
        for p in c.jobs.values():
            self.assertEqual(c.calls[p.key,"read"],3)
            self.assertEqual(c.calls[p.key,"get_t5_binding"],2)
            self.assertEqual(len(p.native_requests),1)
        before=deepcopy(c.calls)
        c.run(101,(0,0))
        self.assertEqual(before,c.calls)
        c.run(401,(0,0))
        self.assertEqual(c.calls[c.a.key,"read"],4)
        self.assertEqual(len(c.a.native_requests),1)

    def test_unconfirmed_publish_never_repeats_in_fast_path(self):
        c=self.case
        c.run(10)
        c.sign(c.a)
        original=c.a.call
        def fail(service,name,args):
            if name=="publish_result":
                raise TimeoutError()
            return original(service,name,args)
        c.a.call=fail
        c.run(311,(0,0))
        self.assertEqual(c.calls[c.a.key,"publish_result"],1)
        self.assertFalse(c.a.results)
        c.a.call=original
        c.run(612,(0,0))
        self.assertEqual(len(c.a.results),1)
        self.assertEqual(c.calls[c.a.key,"reply_issue_thread"],1)

    def test_no_fast_poll_for_pending_or_observation_only(self):
        c=self.case
        c.a.record["status"]="pending"
        c.b.policy["mode"]="observe"
        self.assertEqual(c.run(100,(0,0))["stages"],{"pending":1,"approved":1})
        self.assertEqual(len(c.traces),2)
        self.assertFalse(any(p.native_requests for p in c.jobs.values()))

    def test_deadline_does_not_queue_more_probes(self):
        c=self.case
        c.run(100,(30,60),budget=2)
        self.assertEqual(len(c.traces),2)
        self.assertTrue(all("approval" in item["steps_ms"] for item in c.traces))

    def test_new_receipt_finishes_in_same_sweep_and_closes_fast_window(self):
        c = self.case
        original = c.mail
        def on_read(operation, key, **kwargs):
            if operation == "job":
                project = c.jobs[key]
                if project.sent and not project.history:
                    c.sign(project)
            return original(operation, key, **kwargs)
        c.mail = on_read
        result = c.run(10, (0.01, 0.02))
        self.assertEqual(result["stages"], {"matched": 2})
        for p in c.jobs.values():
            self.assertEqual(c.calls[p.key,"read"],2)
            self.assertEqual(c.calls[p.key,"reply_issue_thread"],1)
            self.assertEqual(c.calls[p.key,"publish_result"],1)
        before = deepcopy(c.calls)
        c.run(311,(0.01,0.02))
        self.assertEqual(before, c.calls)

    def test_round_starts_before_run_finished(self):
        c = self.case
        original = c.mail
        def on_read(operation,key,**kwargs):
            if operation == "job":
                project = c.jobs[key]
                if project.sent and not project.history:
                    c.sign(project)
                    project.history[0]["status"]="running"
                elif project.history:
                    project.history[0]["status"]="completed"
            return original(operation,key,**kwargs)
        c.mail=on_read
        self.assertEqual(c.run(10,(0,0))["stages"],{"matched":2})
        self.assertEqual(c.calls[c.a.key,"publish_result"],1)
        self.assertEqual(c.calls[c.a.key,"read"],3)

    def test_no_second_call_after_delivery_unknown(self):
        c=self.case
        c.a.lose_native_ack=True
        report=c.run(10,(0,0))
        self.assertEqual(report["stages"],{"review":1,"delivered":1})
        self.assertEqual(c.calls[c.a.key,"reply_issue_thread"],1)
        self.assertEqual(c.calls[c.a.key,"read"],1)
        self.assertEqual(c.calls[c.b.key,"read"],3)

    def test_pilot_never_enrolls_another_job_with_same_lead_or_project(self):
        c=self.case
        c.a.policy["pilot_jobs"]={c.b.key:digest(c.b.payload)}
        c.b.policy["pilot_jobs"]={c.b.key:digest(c.b.payload)}
        report=c.run(100)
        self.assertEqual(report["coverage"]["observe"],1)
        self.assertFalse(c.a.native_requests)
        self.assertEqual(len(c.b.native_requests),1)
