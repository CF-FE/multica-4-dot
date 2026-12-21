"""Exercise the role window against a native-shaped in-memory schedule."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import UUID

import role_window as windows


def uid(number):
    return str(UUID(int=number))


class RoleWindowTest(unittest.TestCase):
    def setUp(self):
        self.scratch = TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.clock = datetime(2026, 12, 13, 7, 0, 0, tzinfo=timezone.utc)
        self.enterContext(patch.object(windows, "now", lambda: self.clock))
        self.enterContext(patch.object(windows, "LOCK", Path(self.scratch.name).resolve() / "lock"))
        self.binding = dict(project_id=uid(1), workspace_id=uid(2), owner_id=uid(3), issue_id=uid(4),
                            run_id=uid(5), registration_id=uid(6), slot_id="T007_000_048")
        self.rows = [self.comment(windows.ROOT, None, "11-05 原共享排程", age=-200)]
        self.posts = []
        self.lost = False

    def comment(self, ident, parent, body, *, age=0, **changes):
        stamp = windows.iso(self.clock + timedelta(seconds=age))
        return dict(dict(id=ident, issue_id=windows.SCHEDULE, parent_id=parent, content=body, type="comment",
                         created_at=stamp, updated_at=stamp, revision=1, deleted_at=None, author_type="agent",
                         author_id=self.binding["owner_id"], source_task_id=self.binding["run_id"]), **changes)

    def read(self, *args):
        if args == ("issue", "runs", self.binding["issue_id"], "--active"):
            return [dict(id=self.binding["run_id"], issue_id=self.binding["issue_id"],
                         workspace_id=self.binding["workspace_id"],agent_id=self.binding["owner_id"],
                         status="running",runtime_id=uid(8),trigger_comment_id=uid(16))]
        if args == ("issue", "get", windows.SCHEDULE):
            return dict(id=windows.SCHEDULE, project_id=self.binding["project_id"],
                        workspace_id=self.binding["workspace_id"])
        self.assertEqual(args, ("issue", "comment", "list", windows.SCHEDULE, "--thread", windows.ROOT, "--full"))
        return list(self.rows)

    def post(self, issue, parent, content, key):
        self.assertEqual(issue, windows.SCHEDULE)
        self.assertTrue(content.startswith("/note\n"))
        self.assertEqual(windows.uuid(key), key)
        self.assertNotIn(key, [item[0] for item in self.posts])
        ident = uid(100 + len(self.posts))
        self.posts.append((key, ident))
        self.rows.append(self.comment(ident, parent, content))
        if self.lost:
            raise TimeoutError("lost acknowledgement")
        return ident

    def historical(self, *, managed, returned=False, **changes):
        past = self.clock - timedelta(seconds=100)
        end = self.clock + timedelta(minutes=15)
        if managed:
            document = dict(status="open", registration_id=uid(41), target_revision=2,
                            slot_ids=["T013_000_039"], not_before=windows.iso(past), expires_at=windows.iso(end))
        else:
            document = dict(status="granted", slot_id="T013_000_039",
                            starts_at=windows.iso(past), ends_at=windows.iso(end))
        document.update(resource=windows.RESOURCE, issue_id=uid(42), run_id=uid(43))
        document.update(changes)
        # A historical grant may use pretty-printed JSON.
        body = "/note\n\n" + windows.MARKER + "\n" + json.dumps(document, indent=2)
        self.rows.append(self.comment(uid(50), windows.ROOT, body, age=-99, source_task_id=uid(43)))
        if returned:
            self.rows.append(self.comment(uid(51), uid(50), windows.note("原归还", dict(
                resource=windows.RESOURCE, status="returned", window_id=uid(50))), age=-50, source_task_id=uid(43)))

    def claim(self):
        data = windows.open_window(self.read, self.post, self.binding)
        self.assertEqual(set(data), {"id", "starts_at", "ends_at", "resource", "issue_id", "slot_id", "run_id"})
        return data, dict(self.binding, window_id=data["id"])

    def test_original_run_contract_and_complete_return(self):
        data, bound = self.claim()
        self.assertEqual(windows.verify_window(self.read, bound), data)
        self.assertEqual(self.claim()[0], data)
        result = dict(status="complete", wav_sha256="a"*64,
                      job=dict(pid=27, actual_exit_code=0, own_job_active_processes_after=0))
        released = windows.return_window(self.read, self.post, bound, result)
        self.assertEqual(windows.return_window(self.read, self.post, bound, result), released)
        self.assertEqual(windows.payload(self.rows[-1]["content"])["job_pid"], 27)
        with self.assertRaisesRegex(ValueError, "returned"):
            windows.verify_window(self.read, bound)
        self.assertEqual(len(self.posts), 2)

    def test_historical_open_window_stops_even_if_clock_has_expired(self):
        for managed in (False, True):
            with self.subTest(managed=managed):
                self.rows[:] = self.rows[:1]
                self.historical(managed=managed)
                for delta in (timedelta(), timedelta(hours=2)):
                    with patch.object(windows, "now", lambda: self.clock + delta):
                        with self.assertRaisesRegex(ValueError, "no confirmed return"):
                            self.claim()
        self.assertFalse(self.posts)

    def test_closed_legacy_and_modern_history_can_open_a_window(self):
        self.historical(managed=False, returned=True)
        self.historical(managed=True, returned=True)
        self.rows[-2].update(id=uid(52), created_at=windows.iso(self.clock - timedelta(seconds=40)),
                             updated_at=windows.iso(self.clock - timedelta(seconds=40)))
        self.rows[-1] = self.comment(uid(53), uid(52), windows.note(
            "归还", dict(resource=windows.RESOURCE, status="returned", window_id=uid(52))), age=-20)
        self.claim()
        self.assertEqual(len(self.posts), 1)

    def test_old_plain_comment_return_needs_its_original_parent(self):
        self.rows.append(self.comment(uid(14), windows.ROOT, "早期排程签窗", age=-100))
        sent = windows.note("早期归还", dict(resource=windows.RESOURCE, status="returned", window_id=uid(14)))
        self.rows.append(self.comment(uid(15), windows.ROOT, sent, age=-50))
        with self.assertRaisesRegex(ValueError, "unknown GPU window return"):
            self.claim()
        self.rows[-1]["parent_id"] = uid(14)
        self.claim()

    def test_conflicting_scope_and_short_window(self):
        _, bound = self.claim()
        with self.assertRaisesRegex(ValueError, "not bound"):
            windows.verify_window(self.read, dict(bound, slot_id="T013_000_039"))
        with self.assertRaisesRegex(ValueError, "not bound"):
            windows.verify_window(self.read, dict(bound, run_id=uid(15)))
        self.clock += timedelta(minutes=19)
        with self.assertRaisesRegex(ValueError, "long enough"):
            windows.verify_window(self.read, bound)
        self.assertTrue(windows.return_window(self.read, self.post, bound, dict(status="unclaimed")))

    def test_unknown_result_and_unreclaimed_job_cannot_return(self):
        _, bound = self.claim()
        for result in (dict(status="unknown"),
                       dict(status="complete", wav_sha256="a"*64,
                            job=dict(pid=50, actual_exit_code=0, own_job_active_processes_after=1))):
            with self.assertRaises(ValueError):
                windows.return_window(self.read, self.post, bound, result)
        self.assertEqual(len(self.posts), 1)

    def test_lost_ack_reads_existing_grant_and_return(self):
        self.lost = True
        with self.assertRaises(TimeoutError):
            self.claim()
        _, bound = self.claim()
        result = dict(status="unclaimed")
        self.clock += timedelta(seconds=1)
        with self.assertRaises(TimeoutError):
            windows.return_window(self.read, self.post, bound, result)
        self.assertEqual(windows.return_window(self.read, self.post, bound, result), self.posts[-1][1])
        self.assertEqual(len(self.posts), 2)

    def test_concurrent_roles_cannot_both_grant(self):
        def attempt(number):
            other = dict(self.binding, registration_id=uid(number), slot_id=f"T{number:03d}_001_005")
            try:
                return windows.open_window(self.read, self.post, other)["id"]
            except ValueError:
                return None
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(value is not None for value in pool.map(attempt, [27, 28])), 1)
        self.assertEqual(len(self.posts), 1)

    def test_edited_or_duplicate_json_stops(self):
        self.historical(managed=True, returned=True)
        self.rows[-2]["revision"] = 2
        with self.assertRaisesRegex(ValueError, "edited"):
            self.claim()
        self.rows[-2]["revision"] = 1
        self.rows[-2]["content"] = self.rows[-2]["content"].replace('  "status":', '  "status": "open",\n  "status":')
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.claim()
        self.assertFalse(self.posts)

    def test_first_take_complete_requires_all_original_coordinates(self):
        self.binding.update(issue_id=windows.FIRST_ISSUE,slot_id="T019_083_175")
        _, bound = self.claim()
        result = dict(bound,status="complete",wav_sha256="a"*64,terminal_sha256="e"*64,
                      job=dict(pid=20,actual_exit_code=0,own_job_active_processes_after=0))
        for key, old in dict(window_id=uid(42),run_id=uid(44),registration_id=uid(38),
                             slot_id="T019_000_083").items():
            for value in (old, None):
                wrong=dict(result)
                if value is None:
                    del wrong[key]
                else:
                    wrong[key]=value
                with self.assertRaisesRegex(ValueError,"coordinates"):
                    windows.return_window(self.read,self.post,bound,wrong)
        self.assertEqual(len(self.posts),1)
        self.assertTrue(windows.return_window(self.read,self.post,bound,result))

    def test_first_take_join_only_requires_confirmed_idle_and_no_pending(self):
        self.binding.update(issue_id=windows.FIRST_ISSUE,slot_id="T019_083_175")
        _, bound=self.claim()
        verified=dict(bound,status="unclaimed",generation_calls=0,claim_consumed=False,supervisor_sha256="c"*64,
                      job_started=False,pending=False)
        for record in (dict(status="unclaimed"),dict(bound,status="unclaimed"),
                       dict(verified,pending=True),dict(verified,claim_consumed=True),
                       dict(verified,generation_calls=False),dict(verified,job_started=True),
                       dict(verified,run_id=uid(70)),dict(verified,wav_sha256="a"*64),
                       dict(verified,status="review_candidate")):
            with self.assertRaises(ValueError):
                windows.return_window(self.read,self.post,bound,record)
        self.assertEqual(len(self.posts),1)
        with self.assertRaises(ValueError):
            windows.return_window(self.read,self.post,bound,verified)
        self.lost=True
        supervisor=lambda owner,d: owner==self.binding["owner_id"] and d["supervisor_sha256"]=="c"*64
        with self.assertRaises(TimeoutError):
            windows.return_window(self.read,self.post,bound,verified,supervisor=supervisor)
        with self.assertRaises(ValueError):
            windows.read_windows(self.read,bound)
        self.assertEqual(windows.return_window(self.read,self.post,bound,verified,supervisor=supervisor),self.posts[-1][1])
        self.assertEqual(len(self.posts),2)

    def test_unsafe_foreign_returns_never_reopen_first_take(self):
        self.binding["issue_id"]=windows.FIRST_ISSUE
        _, bound=self.claim()
        result=dict(bound,status="complete",wav_sha256="a"*64,terminal_sha256="b"*64,
                    job=dict(pid=27,actual_exit_code=0,own_job_active_processes_after=0))
        windows.return_window(self.read,self.post,bound,result)
        row=self.rows[-1]
        doc=windows.payload(row["content"])
        with patch.dict(row,source_task_id=uid(88)), self.assertRaises(ValueError):
            windows.owner_history(self.read,bound)
        for key in (*windows.COORDS,"job_active_after","job_pid","job_exit","terminal_sha256","wav_sha256"):
            bad=dict(doc)
            del bad[key]
            with patch.dict(row,content=windows.note("缺字段",bad)), self.assertRaises(ValueError):
                windows.read_windows(self.read,bound)
        for change in (dict(job_exit=False),dict(job_active_after=1),dict(job_pid=0),dict(result="unknown")):
            with patch.dict(row,content=windows.note("坏终态",dict(doc,**change))), self.assertRaises(ValueError):
                windows.read_windows(self.read,bound)

    def test_revoked_still_occupies_until_proven_exit(self):
        self.binding["issue_id"]=windows.FIRST_ISSUE
        _, bound=self.claim()
        for status in ("revoked","cancelled"):
            stop=dict(resource=windows.RESOURCE,status=status,window_id=bound["window_id"])
            self.rows.append(self.comment(uid(180),bound["window_id"],windows.note("停",stop)))
            with self.assertRaises(ValueError):
                windows.verify_window(self.read,bound)
            grants,endings=windows.read_windows(self.read,bound)
            self.assertEqual(set(grants)-set(endings),{bound["window_id"]})
            self.rows.pop()

    def probe(self, bound=None):
        def read(*args):
            if "--roots-only" in args:
                return [dict(self.rows[0],reply_count=len(self.rows)-1)]
            return self.read(*args)
        return windows.probe(read, bound or self.binding)

    def test_station_before_registration(self):
        def read(*args):
            if "--roots-only" in args:
                return [dict(self.rows[0],reply_count=len(self.rows)-1)]
            return self.read(*args)
        spec=dict(self.binding,writer=self.binding["owner_id"],writer_runtime=uid(8))
        current=windows.inventory(read,spec,self.binding["run_id"])
        self.assertEqual(current["status"],"no_outstanding_seen")
        self.assertFalse(current["window_verified"])
        self.assertEqual(self.posts,[])
        self.claim()
        self.assertEqual(windows.inventory(read,spec,self.binding["run_id"])["status"],"busy")

    def test_read_only_feasibility_and_recovery(self):
        self.binding["issue_id"]=windows.FIRST_ISSUE
        with patch.object(windows,"claim_lock",side_effect=AssertionError("write")):
            result=self.probe()
            self.assertEqual(result["status"],"no_grant")
            self.assertEqual(result["trigger_parent"],uid(16))
            self.assertEqual(result["route"],"trigger_parent_only")
            self.assertFalse(result["cross_card_write_verified"])
            with self.assertRaisesRegex(ValueError,"execution Run"):
                windows.probe(self.read,self.binding,writer_runtime=uid(9))
            self.assertFalse(result["execution_permitted"] or result["reservation_created"]
                             or result["cross_host_lock_verified"])
        _, bound=self.claim()
        self.assertEqual(self.probe()["window_id"],bound["window_id"])
        self.assertTrue(self.probe(bound)["window_verified"])
        with self.assertRaises(ValueError):
            self.probe(dict(bound,run_id=uid(55)))
        self.clock+=timedelta(minutes=19)
        self.assertEqual(self.probe()["status"],"insufficient_time")
        with self.assertRaises(ValueError):
            self.probe(bound)
        result=dict(bound,status="complete",wav_sha256="a"*64,terminal_sha256="b"*64,
                    job=dict(pid=27,actual_exit_code=0,own_job_active_processes_after=0))
        closed=windows.return_window(self.read,self.post,bound,result)
        self.assertEqual(self.probe()["return_id"],closed)
        self.assertEqual(len(self.posts),2)

    def test_read_only_probe_cannot_assume_exclusivity(self):
        self.historical(managed=True)
        self.rows[-1]["author_id"]=uid(18)
        self.assertEqual(self.probe()["status"],"busy")
        with patch.dict(self.rows[-1],content_truncated=True), self.assertRaises(ValueError):
            self.probe()
        with self.assertRaises(ValueError):
            windows.probe(lambda *a: [dict(self.rows[0],reply_count=0)] if "--roots-only" in a
                          else self.read(*a),self.binding)
        self.assertFalse(self.posts)
