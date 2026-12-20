"""Verify workspace pickup recovery through the same native HTTP boundary as production."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from test_unblock_native import COORDINATOR, ISSUE, PROJECT, RULE, RUN, SUPPLIER, THREAD, USER, WS
from unblock.pickup import sweep
from unblock.wakeup_gate import gate


LEAD, PREVIOUS_CASE, RETURN, ATTACHMENT, OTHER_RULE = (str(UUID(int=i)) for i in range(31, 36))
CHECKLIST = """<!-- coordination-checklist -->
### 推进清单
交付主责：项目负责人
| ID | 交付项 | 状态 | 主责 | 前置 | 下一步或恢复条件 | 依据 |
| --- | --- | --- | --- | --- | --- | --- |
| inspect | 核对原始附件 | 待接 | - | - | 交给既有原卡负责人核对两份文本 | - |
<!-- /coordination-checklist -->"""


@unittest.skipIf(os.name == "nt", "the profile fixture uses a POSIX shell")
class PickupTransportTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc).replace(microsecond=0)
        self.cutover = (self.now - timedelta(minutes=10)).isoformat()
        moment = (self.now - timedelta(minutes=4)).isoformat()
        self.issue = {
            "id": ISSUE, "workspace_id": WS, "project_id": PROJECT, "status": "in_progress",
            "status_category": "in_progress", "revision": 7, "blocked_count": 0,
            "assignee_type": "agent", "assignee_id": LEAD, "description": CHECKLIST,
            "last_activity_at": moment, "created_at": self.cutover, "updated_at": moment,
            "archived_at": None, "deleted_at": None, "blocked_by": [],
        }
        self.project = {"id": PROJECT, "workspace_id": WS, "visibility": "workspace",
                        "lead_type": "agent", "lead_id": LEAD, "archived_at": None, "status": "in_progress"}
        self.source = {"id": RETURN, "issue_id": ISSUE, "parent_id": THREAD, "type": "comment",
                       "created_at": moment, "updated_at": moment, "revision": 1,
                       "author_type": "member", "author_id": USER, "source_task_id": None,
                       "content": "/note continuation-return.v1 inspect\n仅补原文件，沿原任务核证。"}
        self.source["attachments"] = [{
            "id": ATTACHMENT, "issue_id": ISSUE, "workspace_id": WS, "comment_id": RETURN,
            "uploader_type": "member", "uploader_id": USER, "size_bytes": 14, "filename": "test.txt",
        }]
        self.comments = [{
            "id": THREAD, "issue_id": ISSUE, "type": "comment", "parent_id": None,
            "created_at": self.cutover, "updated_at": self.cutover, "revision": 1,
            "author_type": "member", "author_id": USER, "content": "原任务",
        }, self.source]
        self.appointment = {"instance_id": "tencent", "workspace_id": WS, "coordinator_id": COORDINATOR,
                            "generation": "a" * 32, "confirmed_since": self.cutover}
        self.requests, self.posts, self.runs, self.rules, self.rule_runs, self.bad_requests = (
            [], [], [], [], [], []
        )
        self.cut_comments = set()
        self.lose_ack = False
        self.hide_saved_rules = False
        self.extra_projects = {}
        self.extra_issues = {}
        self.extra_leads = set()
        self.settings = {"instance_id": "tencent", "workspace_id": WS, "mode": "active", "since": self.cutover}
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def exchange(self):
                args = (self.command, self.path)
                fixture.requests.append(args)
                workspace = None if self.path == "/api/me" else WS
                if (self.headers.get("Authorization") != "Bearer mul_fixture_only"
                        or self.headers.get("X-Workspace-ID") != workspace):
                    fixture.bad_requests.append(args)
                    self.send_error(403)
                    return
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                status, content, headers = fixture.route(*args, body)
                if status is None:
                    self.close_connection = True
                    return
                payload = json.dumps(content).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = exchange

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.origin = f"http://127.0.0.1:{server.server_port}"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        binary = home / "multica"
        binary.write_text("#!/bin/sh\n"
                          'test "$1 $2 $3 $4" = "--profile fixture config show" || exit 2\n'
                          f"printf 'Profile: fixture\\nserver_url: {self.origin}\\n'\n")
        binary.chmod(0o700)
        self.registered = [{"instance_id": "tencent", "workspace_id": WS, "project_id": PROJECT,
                            "issue_id": PREVIOUS_CASE, "thread_id": THREAD, "expected_user_id": USER,
                            "origin": self.origin, "allow_private_http": True, "cli_path": str(binary),
                            "cli_profile": "fixture", "appointment_ssh_config": "/fixture/appointment.conf",
                            "notifications_enabled": False}]
        self.database = home / "checkpoint.sqlite"
        with sqlite3.connect(self.database) as db:
            db.execute("""CREATE TABLE unblock_notifications (
                scope_key TEXT NOT NULL, checkpoint_id TEXT NOT NULL, marker TEXT NOT NULL UNIQUE,
                receipt_json TEXT, PRIMARY KEY (scope_key, checkpoint_id))""")
        token = patch.dict(os.environ, {"MULTICA_UNBLOCK_ACCESS_TOKEN": "mul_fixture_only"})
        token.start()
        self.addCleanup(token.stop)
        assignment = patch("unblock.pickup.read_appointment", return_value=self.appointment)
        self.appointment_read = assignment.start()
        self.addCleanup(assignment.stop)

    def route(self, method, path, body):
        url = urlsplit(path)
        addr = url.path
        parts = addr.split("/")
        issue_id = parts[3] if parts[:3] == ["", "api", "issues"] and len(parts) >= 4 else None
        issue = self.extra_issues.get(issue_id)
        if issue_id == ISSUE:
            issue = (self.issue, self.comments, self.runs, self.rules)
        if method == "POST" and issue and parts[4:] == ["wakeups"]:
            payload = json.loads(body)
            self.posts.append({"issue_id": issue_id, **payload})
            start = self.now
            expiry = payload.get("expires_in_seconds", 60)
            rule = {
                **payload, "id": RULE, "workspace_id": WS, "issue_id": issue_id, "created_by": USER,
                "source_task_id": None, "created_by_agent": False, "revision": 1, "enabled": True,
                "last_task_id": None, "event_types": ["issue.status_changed"], "expiry_seconds": expiry,
                "created_at": start.isoformat(), "expires_at": (start + timedelta(seconds=expiry)).isoformat(),
            }
            issue[3].append(rule)
            return (None, None, {}) if self.lose_ack else (201, rule, {})
        query = parse_qs(url.query)
        if method == "GET":
            public_projects = [self.project, *self.extra_projects.values()]
            active_cards = [self.issue, *(rows[0] for rows in self.extra_issues.values())]
            path_to_body = {
                "/api/me": {"id": USER},
                f"/api/agents/{COORDINATOR}": {"id": COORDINATOR, "workspace_id": WS, "archived_at": None},
                f"/api/agents/{LEAD}": {"id": LEAD, "workspace_id": WS, "archived_at": None},
                f"/api/projects/{PROJECT}": self.project,
                "/api/issue-statuses": {"statuses": [{"workspace_id": WS,
                    "key": "in_progress", "category": "in_progress"}]},
                "/api/projects": {"projects": public_projects, "total": len(public_projects), "has_more": False},
                "/api/issues": {"issues": active_cards, "total": len(active_cards), "has_more": False},
            }
            path_to_body.update({f"/api/projects/{k}": p for k, p in self.extra_projects.items()})
            path_to_body.update({f"/api/agents/{k}": {"id": k, "workspace_id": WS, "archived_at": None}
                                 for k in self.extra_leads})
            if issue:
                card, comments, runs, rules = issue
                suffix = f"/api/issues/{issue_id}"
                path_to_body.update({
                    suffix: card,
                    suffix + "/comments": [c for c in comments
                                           if not query.get("roots_only") or not c["parent_id"]],
                    suffix + "/task-runs": runs,
                    suffix + "/wakeups": [] if self.hide_saved_rules else rules,
                    suffix + f"/wakeups/{RULE}/runs": self.rule_runs,
                })
            if addr in path_to_body:
                headers = {"X-Comments-Truncated": "true"} if (
                    issue_id in self.cut_comments and addr.endswith("/comments")
                ) else {}
                return 200, path_to_body[addr], headers
        self.bad_requests.append((method, path))
        return 404, {}, {}

    def tick(self, seconds=0, *, applying=True, **options):
        report = sweep(self.settings, self.registered, self.database,
                       self.now + timedelta(seconds=seconds), applying=applying, **options)
        self.assertEqual(self.bad_requests, [])
        return report

    def claims(self):
        with sqlite3.connect(self.database) as db:
            return db.execute("SELECT marker, receipt_json FROM unblock_notifications").fetchall()

    def stage_return(self):
        self.settings["continuation_since"] = self.cutover
        self.issue["description"] = CHECKLIST.replace("待接", "等待").replace(
            "交给既有原卡负责人核对两份文本", "等待下一步许可")
        self.comments[0]["content"] = f"[@负责人](mention://agent/{LEAD}) 请核本次交件"
        self.source.update(author_type="agent", author_id=LEAD, source_task_id=RUN,
                           attachments=[], content="10:00 完成本步，等待下一步许可。")
        self.runs.append(dict(id=RUN, agent_id=LEAD, issue_id=ISSUE, workspace_id=WS,
                              status="completed", trigger_comment_id=THREAD,
                              created_at=self.cutover, started_at=self.cutover,
                              completed_at=self.source["created_at"]))

    def failed_assignment(self):
        self.settings.update(failure_since=self.cutover, continuation_since=self.cutover)
        self.issue.update(assignee_id=SUPPLIER, description=CHECKLIST.replace("待接", "在办").replace("文本 | -", "文本 | 原件"))
        self.source.update(author_type="agent", author_id=SUPPLIER, source_task_id=RUN,
                           parent_id=None, attachments=[],
                           content="本次任务被工作区权限问题阻塞，尚未能读取原件，也未执行产物处理。缺少 WRITE_OWNER。")
        start = (self.now - timedelta(minutes=6)).isoformat()
        self.runs.append(dict(id=RUN, agent_id=SUPPLIER, issue_id=ISSUE, workspace_id=WS,
                              status="completed", kind="direct", trigger_comment_id=None,
                              attribution=dict(precise=True, evidence=dict(kind="issue_assignment", ref_id=ISSUE)),
                              created_at=start, started_at=start, completed_at=self.source["created_at"],
                              result=None))

    def test_terminal_assignment_failure_only_asks_coordinator_once(self):
        self.failed_assignment()
        self.comments[0].update(content="以后按 AUTHZ-REQUEST/1 办理")
        self.comments.append(dict(self.comments[0], id=OTHER_RULE, author_type="agent", author_id=LEAD,
                                  content="之前一项遇权限拒绝即停。"))
        before = (self.now - timedelta(minutes=5)).isoformat()
        self.comments.append(dict(self.comments[0], id=ATTACHMENT, author_type="agent", author_id=LEAD,
                                  created_at=before, updated_at=before, content="已派出，最迟 15:30 复查"))
        self.assertEqual(self.tick(-100)["grace"], 1)
        self.assertEqual(self.tick()["checks"][0]["kind"], "execution_unconfirmed")
        self.tick(10, release="restart")
        post, = self.posts
        self.assertEqual((post["parent_comment_id"], post["agent_id"]), (RETURN, COORDINATOR))
        self.assertNotIn("WRITE_OWNER", post["instruction"])
        self.assertEqual(len(self.claims()), 1)

    def test_failed_assignment_waits_for_wakeup_and_rechecks_assignee(self):
        self.failed_assignment()
        self.runs[0].update(status="failed")
        self.comments.clear()
        self.rules.append(dict(id=OTHER_RULE, workspace_id=WS, issue_id=ISSUE, enabled=True))
        self.assertTrue(self.tick()["covered"])
        self.rules.clear()
        self.assertEqual(self.tick(1)["inspected"], 0)
        real = gate
        def reassign(*args):
            result = real(*args)
            if args[1] == "claim":
                self.issue.update(assignee_id=LEAD)
            return result
        with patch("unblock.pickup.gate", reassign):
            self.assertEqual(self.tick(181)["checks"][0]["source_run"], RUN)
        self.assertFalse(self.posts)

    def test_failed_assignment_without_post_recovers_on_issue_after_lost_ack(self):
        self.failed_assignment()
        self.comments.clear()
        self.runs[0].update(status="timed_out", result=None)
        self.lose_ack = True
        self.tick()
        self.settings.pop("failure_since")
        self.settings["mode"] = "drain"
        self.tick(10, release="next")
        post, = self.posts
        self.assertIsNone(post["parent_comment_id"])
        self.assertEqual(post["agent_id"], COORDINATOR)
        token = self.claims()[0][0].removeprefix("unblock.v1:")
        self.assertEqual(self.reservation("status", token, "tencent"), "done")

    def test_no_failure_nudge_on_stale_held_unrelated_or_addressed_report(self):
        self.failed_assignment()
        for obj, change in [
            (self.settings, dict(failure_since=None)),
            (self.settings, dict(failure_since=self.now.isoformat())),
            (self.issue, dict(assignee_id=LEAD)), (self.issue, dict(stage=1)),
            (self.issue, dict(description="本卡暂停\n" + CHECKLIST)),
            (self.source, dict(source_task_id=None)), (self.source, dict(revision=2)),
            (self.source, dict(content="工作区初始化失败后已恢复，未执行其它事项。")),
            (self.source, dict(content="权限不足导致工作区准备失败，但已交件，未执行其它事项。")),
            (self.comments[0], dict(content="请先不要执行，等我通知。")),
            (self.comments[0], dict(content="只回件，停止执行。")),
            (self.comments[0], dict(author_id=LEAD, author_type="agent", content="停止执行。")),
            (self.source, dict(content="已交件")), (self.source, dict(parent_id=THREAD)),
            (self.source, dict(content=f"[@负责人](mention://agent/{LEAD}) 工作区失败，未执行。")),
            (self.source, dict(content="T5 受管单，工作区失败，未执行。")),
            (self.runs[0], dict(status="running")), (self.runs[0], dict(status="cancelled")),
            (self.runs[0], dict(kind="wakeup")),
            (self.runs[0], dict(attribution=None)),
            (self.runs[0]["attribution"], dict(precise=False)),
            (self.runs[0]["attribution"]["evidence"], dict(ref_id=OTHER_RULE)),
            (self.comments[0], dict(content="是否同意以下限定授权？\nAUTHZ-REQUEST/1 {}")),
        ]:
            with self.subTest(change=change), patch.dict(obj, change):
                self.assertFalse(self.tick(applying=False)["checks"])
        self.comments.append(dict(self.comments[0], id=OTHER_RULE, author_id=LEAD,
                                  author_type="agent", created_at=self.now.isoformat(), content="我已接回"))
        self.assertFalse(self.tick()["checks"])

    def test_lead_return_waiting_on_permission_is_not_silently_dropped(self):
        self.stage_return()
        self.assertEqual(self.tick(applying=False)["checks"][0]["kind"], "permission_path_unconfirmed")
        self.assertFalse(self.posts)
        self.comments.append(dict(self.comments[0], id=ATTACHMENT, content="/note\n归档",
                                  created_at=self.now.isoformat(), updated_at=self.now.isoformat()))
        self.issue.update(last_activity_at=self.now.isoformat(), revision=8)
        self.tick()
        post, = self.posts
        self.assertEqual(post["agent_id"], COORDINATOR)
        self.assertEqual(post["parent_comment_id"], RETURN)
        self.assertIn("continuation-review.v1", post["instruction"])
        self.assertNotIn("10:00", post["instruction"])
        self.issue.update(revision=9)
        self.tick(15, release="new-build")
        self.assertEqual(len(self.posts), 1)

    def test_no_followup_on_untrusted_incomplete_or_paused_exchange(self):
        self.stage_return()
        for obj, change in [
            (self.issue, dict(status="backlog")), (self.issue, dict(status="started_3")),
            (self.issue, dict(assignee_id=SUPPLIER)), (self.issue, dict(stage=2)),
            (self.issue, dict(metadata={"approval": "unknown"})),
            (self.issue, dict(blocked_count=1, blocked_by=[dict(via="stage", closed=False)])),
            (self.comments[0], dict(author_id=SUPPLIER)), (self.source, dict(source_task_id=None)),
            (self.source, dict(revision=2)), (self.source, dict(content="最迟 15:30 复查")),
            (self.source, dict(content="外部排期，待回复")), (self.source, dict(content="已经暂停")),
            (self.source, dict(content="T5 受管")), (self.source, dict(parent_id=OTHER_RULE)),
            (self.source, dict(content=f"[@经办](mention://agent/{SUPPLIER}) 交接")),
            (self.source, dict(content=f"[@本人](mention://member/{USER}) 请决定")),
            (self.runs[0], dict(status="failed")), (self.runs[0], dict(status="running")),
            (self.settings, dict(continuation_since=self.now.isoformat())),
            (self.settings, dict(continuation_since=None)),
        ]:
            with self.subTest(change=change), patch.dict(obj, change):
                self.assertFalse(self.tick(applying=False)["checks"])
        self.comments[0]["parent_id"] = ATTACHMENT
        self.comments.append(dict(self.comments[0], id=ATTACHMENT, parent_id=None, content="明确暂停"))
        self.assertFalse(self.tick(applying=False)["checks"])
        self.assertFalse(self.posts)

    def test_answer_without_effect_and_scheduled_recheck_bypass_unchanged_cache(self):
        self.stage_return()
        self.source["content"] = f"[@公子](mention://member/{USER}) 限定范围请示"
        reply = dict(self.comments[0], id=ATTACHMENT, parent_id=RETURN,
                     created_at=self.source["created_at"], updated_at=self.source["created_at"],
                     content="同意")
        self.comments.append(reply)
        self.source["created_at"] = self.source["updated_at"] = (
            self.now - timedelta(minutes=5)).isoformat()
        for text in ("收到", "拒绝", "不同意", "暂缓", "先停", "同意吗？", "这次不可以执行", "还没有批准，请等待",
                     "同意，但不要启动，等我通知。", "同意，条件未齐先不动"):
            with patch.dict(reply, content=text):
                self.assertFalse(self.tick(applying=False)["checks"])
        self.assertEqual(self.tick(applying=False)["checks"][0]["kind"], "reply_unconfirmed")
        run = dict(self.runs[0], id=OTHER_RULE, trigger_comment_id=ATTACHMENT,
                   created_at=reply["created_at"], started_at=reply["created_at"], status="running")
        self.runs.append(run)
        self.assertEqual(self.tick()["busy"], 1)
        run["status"] = "completed"
        self.rules.append(dict(id=RULE, workspace_id=WS, issue_id=ISSUE, enabled=True,
                               agent_id=LEAD, kind="at", mode="once", instruction="复查原答复",
                               next_fire_at=(self.now + timedelta(seconds=10)).isoformat(),
                               parent_comment_id=ATTACHMENT))
        self.assertTrue(self.tick()["covered"])
        self.assertEqual(self.tick(180)["inspected"], 0)
        self.assertEqual(self.posts, [])
        self.rules.clear()
        self.tick(192)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0]["parent_comment_id"], ATTACHMENT)

    def test_expired_followup_real_run_without_result_one_claim_even_on_lost_ack(self):
        self.stage_return()
        self.source["content"] = "本阶段完成，最迟 15:30 复查。"
        self.assertFalse(self.tick(applying=False)["checks"])
        self.runs.append(dict(self.runs[0], id=OTHER_RULE, trigger_comment_id=None))
        self.rules.append(dict(id=SUPPLIER, workspace_id=WS, issue_id=ISSUE, enabled=False,
                               agent_id=LEAD, kind="at", mode="once", instruction="到期复查",
                               parent_comment_id=RETURN, last_task_id=OTHER_RULE, fire_count=1,
                               last_task_status="completed"))
        self.lose_ack = True
        self.assertEqual(self.tick()["checks"][0]["kind"], "due_unconfirmed")
        self.assertEqual(len(self.claims()), 1)
        self.assertEqual(len(self.posts), 1)
        self.assertIsNone(self.claims()[0][1])
        self.settings.pop("continuation_since")
        self.settings["mode"] = "drain"
        self.tick(10, release="next-build")
        token = self.claims()[0][0].removeprefix("unblock.v1:")
        self.assertEqual(self.reservation("status", token, "tencent"), "done")
        self.assertEqual(len(self.posts), 1)

    def test_no_reminder_on_receipt_only_or_stopped_request(self):
        self.stage_return()
        for text in ("仅按原线程核实缺口，停止执行。", "只回件，本轮仅登记，不再办理。", "T5 受管单，只等 Worker。"):
            with patch.dict(self.comments[0], content=self.comments[0]["content"] + text):
                self.assertFalse(self.tick(applying=False)["checks"])
        with patch.dict(self.issue, description="本卡暂停，禁止推进。\n" + self.issue["description"]):
            self.assertFalse(self.tick(applying=False)["checks"])
        self.comments.append(dict(self.comments[0], id=ATTACHMENT, content="全卡暂停"))
        self.assertFalse(self.tick(applying=False)["checks"])

    def test_continuation_changes_before_send_never_start_a_worker(self):
        self.stage_return()
        real = gate
        def change(*args):
            result = real(*args)
            if args[1] == "claim":
                self.project.update(lead_id=SUPPLIER)
            return result
        with patch("unblock.pickup.gate", change):
            self.tick()
        self.assertFalse(self.posts)
        self.assertFalse(self.claims())

    def test_completed_stage_with_historical_limits_and_quiet_note(self):
        self.stage_return()
        self.comments[0]["parent_id"] = ATTACHMENT
        self.comments.append(dict(self.comments[0], id=ATTACHMENT, parent_id=None,
                                  content="不要以等许可为由搁置准备，核时效、撤销。按原入口，T5 受管转达另办。"))
        self.assertEqual(self.tick(applying=False)["checks"][0]["source"], RETURN)
        self.comments[0]["content"] += " 暂停"
        self.assertFalse(self.tick(applying=False)["checks"])
        self.comments[0]["content"] = f"[@负责人](mention://agent/{LEAD}) 请核收"
        self.comments[-1]["content"] = "AUTHZ-REQUEST/1 {}"
        self.assertFalse(self.tick(applying=False)["checks"])

    def test_next_step_check_after_silent_interval_without_redeploy_or_lead_change(self):
        self.stage_return()
        self.issue["description"] = CHECKLIST
        self.assertEqual(self.tick(applying=False)["checks"][0]["kind"], "next_step_unconfirmed")
        self.issue["description"] = CHECKLIST.replace("待接", "等待")
        self.assertFalse(self.tick(applying=False)["checks"])
        self.issue["description"] = CHECKLIST
        self.runs[0]["completed_at"] = (self.now - timedelta(seconds=30)).isoformat()
        self.assertEqual(self.tick()["grace"], 1)
        self.assertEqual(self.tick(155, applying=False)["checks"][0]["kind"], "next_step_unconfirmed")
        self.assertFalse(self.posts)

    def test_concurrent_stage_followup_one_delivery(self):
        self.stage_return()
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(self.tick, [0, 1]))
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(len(self.claims()), 1)

    def empty_card(self):
        self.settings["ownership_since"] = self.cutover
        self.issue.update(assignee_type=None, assignee_id=None, description="",
                          creator_type="member", creator_id=USER, parent_issue_id=None)
        self.comments.clear()

    def test_new_unassigned_issue_has_one_issue_level_review_after_grace(self):
        self.empty_card()
        self.tick()
        self.issue.update(revision=8, updated_at=self.now.isoformat())
        self.tick(179)
        self.assertFalse(self.posts)
        self.tick(181)
        sent, = self.posts
        self.assertIsNone(sent["parent_comment_id"])
        self.assertEqual(sent["agent_id"], COORDINATOR)
        self.assertIn("ownership-review.v1", sent["instruction"])
        self.assertIn(ISSUE, sent["instruction"])
        self.issue.update(revision=9)
        self.tick(400)
        self.assertEqual(len(self.posts), 1)

    def test_ownership_recheck_without_activity_and_recurrence(self):
        self.empty_card()
        self.tick()
        self.tick(181)
        self.assertEqual(self.tick(1082)["ownership"][0]["status"], "unknown_delivery")
        self.assertEqual(len(self.posts), 1)
        self.issue.update(assignee_id=USER, assignee_type="member")
        self.tick(1090)
        self.issue.update(assignee_id=None, assignee_type=None)
        self.tick(1100)
        self.tick(1300)
        # An unresolved registration is never overridden by a new episode.
        self.assertEqual(len(self.posts), 1)

    def test_ownership_preview_and_protected_cases(self):
        self.empty_card()
        report = self.tick(applying=False)
        self.assertEqual(report["ownership"][0]["status"], "preview")
        self.assertFalse(self.claims())
        self.tick()
        original = self.issue.copy()
        for delta in (dict(parent_issue_id=PREVIOUS_CASE), dict(description=CHECKLIST),
                      dict(description="等待授权"), dict(metadata={"managed": True}),
                      dict(status_category="backlog"), dict(creator_id=OTHER_RULE),
                      dict(blocked_count=1), dict(restricted=True)):
            self.issue.update(delta)
            self.tick(210)
            self.issue.update(original)
            for key in delta.keys() - original.keys():
                del self.issue[key]
        self.project["visibility"] = "private"
        self.tick(225)
        self.assertFalse(self.posts)

    def test_ownership_no_race_with_handoff_or_appointment_change(self):
        self.empty_card()
        self.tick()
        self.issue.update(assignee_id=USER, assignee_type="member")
        self.tick(150)
        self.assertEqual(self.tick(210)["ownership"], [])
        self.issue.update(assignee_id=None, assignee_type=None)
        self.tick(250)
        self.appointment_read.side_effect = [self.appointment, dict(self.appointment, generation="b"*32)]
        self.tick(440)
        self.assertFalse(self.posts)
        self.assertFalse(self.claims())

    def test_ownership_historical_or_inflight_evidence_defers_to_original_handler(self):
        self.empty_card()
        self.tick()
        self.runs.append({"status":"queued", "id":RUN, "agent_id":LEAD,
                          "issue_id":ISSUE, "workspace_id":WS, "project_id":PROJECT})
        self.tick(181)
        self.runs.clear()
        self.comments.append(self.source)
        self.tick(1200)
        self.comments.clear()
        self.rules.append({"enabled":True})
        self.tick(2400)
        self.assertEqual(self.posts, [])

    def test_ownership_issue_level_recovery_after_ack_loss_and_drain(self):
        self.empty_card()
        self.lose_ack = True
        self.tick()
        self.tick(185)
        self.assertIsNone(self.claims()[0][1])
        self.assertEqual(self.posts[0]["parent_comment_id"], None)
        started = (self.now + timedelta(seconds=1)).isoformat()
        self.rules[0].update(enabled=False, last_task_id=RUN, last_task_status="running")
        event = {"id":RUN, "status":"running", "created_at":started, "started_at":started}
        self.rule_runs.append(event)
        self.runs.append({**event, "issue_id":ISSUE, "workspace_id":WS, "agent_id":COORDINATOR})
        self.settings["mode"] = "drain"
        self.tick(240)
        receipt = json.loads(self.claims()[0][1])
        self.assertEqual(receipt["run_id"], RUN)
        self.assertIsNone(receipt["thread_id"])
        self.assertEqual(len(self.posts), 1)

    def test_missing_project_lead_collapses_cards_and_preserves_member_lead(self):
        self.empty_card()
        self.issue.update(assignee_type="agent", assignee_id=LEAD)
        self.extra_issues[OTHER_RULE] = (dict(self.issue, id=OTHER_RULE), [], [], [])
        self.project.update(lead_type="member", lead_id=USER)
        self.assertFalse(self.tick()["ownership"])
        self.project.update(lead_type=None, lead_id=None)
        self.assertEqual(self.tick(10)["ownership"][0]["count"], 2)
        self.tick(200)
        self.tick(405)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.posts[0]["agent_id"], COORDINATOR)

    def test_ownership_gate_and_concurrent_sweeps(self):
        self.empty_card()
        self.tick()
        self.assertEqual(self.reservation("claim", "b"*64), "won")
        self.tick(181)
        self.assertFalse(self.posts)
        self.assertEqual(self.reservation("abort", "b"*64), "released")
        self.tick(200)
        self.assertFalse(self.posts)  # deferred check keeps its due time
        with ThreadPoolExecutor(max_workers=2) as threads:
            for f in [threads.submit(self.tick, 362) for _ in range(2)]:
                f.result()
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(len(self.claims()), 1)

    def test_project_vacancy_rearms_only_after_restoration(self):
        self.empty_card()
        self.issue.update(assignee_type="agent", assignee_id=LEAD)
        self.project.update(lead_type=None, lead_id=None)
        self.tick()
        self.tick(181)
        self.extra_issues[OTHER_RULE] = (dict(self.issue, id=OTHER_RULE), [], [], [])
        self.tick(1200)
        self.assertEqual(len(self.posts), 1)
        self.project.update(lead_type="agent", lead_id=LEAD)
        self.tick(1210)
        self.project.update(lead_type=None, lead_id=None)
        self.tick(1220)
        self.tick(1410)
        self.assertEqual([r["issue_id"] for r in self.posts], [ISSUE, OTHER_RULE])

    def test_ownership_old_issue_missing_project_and_member_owner_never_send(self):
        self.empty_card()
        self.issue["created_at"] = (self.now - timedelta(days=1)).isoformat()
        self.assertEqual(self.tick()["ownership"][0]["status"], "manual_review")
        self.issue.update(project_id=None)
        self.assertEqual(self.tick(185)["ownership"][0]["status"], "no_project")
        self.issue.update(project_id=PROJECT, assignee_type="member", assignee_id=USER)
        self.assertFalse(self.tick(390)["ownership"])
        self.assertFalse(self.posts)

    def test_ownership_rechecks_before_post_and_does_not_replay_unknown(self):
        self.empty_card()
        self.tick()
        def changed():
            self.issue.update(assignee_id=LEAD, assignee_type="agent")
            return True
        self.tick(200, guard=changed)
        self.assertFalse(self.posts)
        self.assertFalse(self.claims())

    def reservation(self, action, token, owner="cloud"):
        return gate(self.database, action, WS, PROJECT, ISSUE, token, owner)

    def test_native_write_and_loss_reconcile_same_fact_after_restart(self):
        self.lose_ack = True
        self.hide_saved_rules = True
        self.tick()
        self.assertEqual(len(self.posts), 1)
        sent, = self.posts
        self.assertEqual((sent["agent_id"], sent["parent_comment_id"], sent["mode"]),
                         (COORDINATOR, RETURN, "once"))
        self.assertIn(RETURN, sent["instruction"])
        self.assertNotIn("仅补原文件", sent["instruction"])
        marker, receipt = self.claims()[0]
        self.assertIn(marker, sent["instruction"])
        self.assertIsNone(receipt)
        token = marker.removeprefix("unblock.v1:")
        self.assertEqual(self.reservation("status", token, "tencent"), "pending")
        self.assertEqual(self.reservation("claim", "b" * 64), "busy")
        self.tick(3)
        self.assertEqual(len(self.posts), 1)

        self.hide_saved_rules = False
        self.settings["mode"] = "drain"
        self.tick(5)
        self.assertEqual(self.reservation("status", token, "tencent"), "done")
        self.assertEqual(self.claims(), [(marker, None)])
        self.assertEqual(self.reservation("claim", "b" * 64), "busy")

        started = (self.now + timedelta(seconds=1)).isoformat()
        self.rules[0].update(enabled=False, last_task_id=RUN, last_task_status="running")
        event = {"id": RUN, "status": "running", "created_at": started, "started_at": started}
        self.rule_runs.append(event)
        self.runs.append({**event, "issue_id": ISSUE, "workspace_id": WS, "agent_id": COORDINATOR,
                          "trigger_comment_id": RETURN})
        self.settings["mode"] = "drain"
        self.tick(8)
        self.settings["mode"] = "active"
        self.tick(9)
        self.assertEqual(len(self.posts), 1)
        [(actual_marker, receipt)] = self.claims()
        self.assertEqual(actual_marker, marker)
        self.assertEqual(json.loads(receipt)["run_id"], RUN)

    def test_preview_observes_but_never_claims_or_writes(self):
        result = self.tick(applying=False)
        self.assertIn(("GET", f"/api/issues/{ISSUE}/comments"), self.requests)
        self.assertEqual([c["status"] for c in result["checks"]], ["preview"])
        self.appointment_read.assert_not_called()
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])

    def test_no_legacy_cards_required_and_redeploy_does_not_repeat(self):
        for release in ("first", "second"):
            sweep(self.settings, [], self.database, self.now, connections=self.registered,
                  release=release)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(len(self.claims()), 1)

    def test_stage_and_waiting_never_release_material(self):
        self.issue.update(blocked_count=1, blocked_by=[{"closed": False, "via": "stage"}])
        self.tick()
        self.issue.update(blocked_count=0, blocked_by=[], revision=8,
                          description=CHECKLIST.replace("待接", "等待"))
        self.tick()
        self.assertEqual(self.posts, [])
        self.appointment_read.assert_not_called()

    def test_archive_note_with_attachment_does_not_create_pickup(self):
        self.source["content"] = "/note\n仅归档附件，沿原任务保存。"
        result = self.tick()
        self.assertEqual(result["checks"], [])
        self.appointment_read.assert_not_called()
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])

    def test_expired_unknown_attempt_with_later_attachment_on_same_item(self):
        self.lose_ack = True
        self.tick()
        self.rules[0]["enabled"] = False
        new_id, new_file = (str(UUID(int=i)) for i in range(60, 62))
        later = (datetime.fromisoformat(self.source["created_at"]) + timedelta(seconds=15)).isoformat()
        self.comments.append({**self.source, "id": new_id, "created_at": later, "updated_at": later,
                              "attachments": [{**self.source["attachments"][0],
                                               "id": new_file, "comment_id": new_id}]})
        self.issue.update(last_activity_at=later, updated_at=later, revision=8)
        self.tick(70)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(len(self.claims()), 1)

    def test_named_failed_pickup_must_match_lead_and_original_comment(self):
        mention = f"[@项目负责人](mention://agent/{LEAD}) 核原证。"
        self.source.update(content=mention, attachments=[])
        self.runs.append({"id": RUN, "workspace_id": WS, "issue_id": ISSUE, "agent_id": LEAD,
                          "status": "failed", "created_at": self.source["created_at"],
                          "completed_at": self.source["created_at"], "trigger_comment_id": THREAD})
        self.tick()
        self.assertEqual(self.posts, [])
        self.runs[0]["trigger_comment_id"] = RETURN
        self.issue["revision"] += 1
        self.source["content"] = "> " + mention
        self.tick()
        self.assertEqual(self.posts, [])
        self.source["content"] = mention
        self.issue["revision"] += 1
        result = self.tick()
        [sent] = self.posts
        self.assertEqual(sent["parent_comment_id"], RETURN)
        self.assertIn("failed_pickup", [c.get("kind") for c in result["checks"]])

    def test_one_post_when_two_workers_scan_the_same_fact(self):
        with ThreadPoolExecutor(max_workers=2) as threads:
            results = [threads.submit(self.tick) for _ in range(2)]
            for result in results:
                result.result()
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(len(self.claims()), 1)

    def test_skip_existing_run_and_wakeup_before_claim(self):
        self.runs.append({"id": RUN, "workspace_id": WS, "issue_id": ISSUE, "agent_id": LEAD,
                          "status": "waiting_local_directory", "created_at": self.source["created_at"]})
        self.tick()
        self.runs.clear()
        self.rules.append({"id": RULE, "workspace_id": WS, "issue_id": ISSUE, "agent_id": COORDINATOR,
                           "enabled": True, "parent_comment_id": RETURN, "instruction": "原复查",
                           "mode": "once", "kind": "at", "next_fire_at": (self.now + timedelta(minutes=2)).isoformat()})
        self.tick(10)
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])

    def test_cloud_reservation_blocks_only_the_current_pickup_attempt(self):
        self.assertEqual(self.reservation("claim", "a" * 64), "won")
        first = self.tick()["checks"]
        self.assertEqual([(row["status"], row.get("reason")) for row in first],
                         [("deferred", "wakeup_gate_busy")])
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])
        self.assertEqual(self.reservation("abort", "a" * 64), "released")
        self.tick(5)
        self.assertEqual(len(self.posts), 1)

    def test_native_subscription_registered_after_reservation_stops_pickup(self):
        captured = []

        def reserve(path, action, workspace, project, issue, token, owner):
            result = gate(path, action, workspace, project, issue, token, owner)
            if action == "claim" and result == "won":
                captured.append(token)
                self.rules.append({"id": OTHER_RULE, "workspace_id": WS, "issue_id": ISSUE,
                                   "agent_id": COORDINATOR, "enabled": False,
                                   "parent_comment_id": THREAD, "instruction": "原生终态订阅",
                                   "mode": "once", "kind": "event", "fire_count": 0,
                                   "event_types": ["task.failed"], "filter_task_id": None,
                                   "last_task_id": None})
            return result

        with patch("unblock.pickup.gate", side_effect=reserve):
            first = self.tick()["checks"]
        self.assertEqual([(row["status"], row.get("reason")) for row in first],
                         [("deferred", "wakeup_exists")])
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])
        [token] = captured
        self.assertEqual(self.reservation("status", token, "tencent"), "absent")
        self.tick(5)
        self.assertEqual(self.posts, [])

        self.rules[0]["disabled_at"] = self.now.isoformat()
        self.tick(10)
        self.assertEqual(len(self.posts), 1)

    def test_started_managed_cloud_wakeup_blocks_the_same_parent_only(self):
        self.source.update(content=f"[@项目负责人](mention://agent/{LEAD}) 核原证。", attachments=[])
        instant = self.source["created_at"]
        self.runs.append({"id": RUN, "workspace_id": WS, "issue_id": ISSUE, "agent_id": LEAD,
                          "status": "failed", "created_at": instant, "started_at": instant,
                          "completed_at": instant, "trigger_comment_id": RETURN})
        self.rules.append({"id": OTHER_RULE, "workspace_id": WS, "issue_id": ISSUE, "agent_id": LEAD,
                           "enabled": False, "parent_comment_id": RETURN, "kind": "event",
                           "mode": "once", "last_task_id": RUN, "last_task_status": "failed",
                           "instruction": "dot-wakeup.v1:" + "b" * 64 + "\n原云端提醒"})
        result = self.tick()
        self.assertEqual([(row["status"], row.get("reason")) for row in result["checks"]],
                         [("deferred", "wakeup_exists")])
        self.assertEqual(self.posts, [])
        self.rules[0]["parent_comment_id"] = THREAD
        self.tick(5)
        self.assertEqual(len(self.posts), 1)

    def test_in_flight_first_project_does_not_block_second_project(self):
        other_project, other_issue, other_lead, other_thread, other_return, other_attachment = (
            str(UUID(int=i)) for i in range(40, 46)
        )
        self.extra_projects[other_project] = {**self.project, "id": other_project, "lead_id": other_lead}
        self.extra_leads.add(other_lead)
        self.runs.append({"id": RUN, "workspace_id": WS, "issue_id": ISSUE, "agent_id": LEAD,
                          "status": "running", "created_at": self.source["created_at"]})
        other = {**self.issue, "id": other_issue, "project_id": other_project, "assignee_id": other_lead}
        fresh = {**self.source, "id": other_return, "issue_id": other_issue, "parent_id": other_thread,
                 "attachments": [{**self.source["attachments"][0], "id": other_attachment,
                                  "comment_id": other_return, "issue_id": other_issue}]}
        notes = [{**self.comments[0], "id": other_thread, "issue_id": other_issue}, fresh]
        self.extra_issues[other_issue] = (other, notes, [], [])
        result = self.tick()
        self.assertEqual((result["projects"], result["busy"]), (2, 1))
        [sent] = self.posts
        self.assertEqual((sent["issue_id"], sent["parent_comment_id"]), (other_issue, other_return))
        scope = json.loads(sent["instruction"].splitlines()[0])
        self.assertEqual((scope["project_id"], scope["issue_id"]), (other_project, other_issue))

    def test_waits_for_grace_and_rechecks_activity_without_duplicate_models(self):
        post_at = (self.now - timedelta(minutes=1)).isoformat()
        self.source.update(created_at=post_at, updated_at=post_at)
        self.issue.update(last_activity_at=post_at, updated_at=post_at)
        result = self.tick()
        self.assertEqual(result["grace"], 1)
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])
        self.source.update(created_at=(self.now - timedelta(minutes=4)).isoformat())
        self.issue.update(last_activity_at=self.source["created_at"])
        self.tick()
        requests_before = len(self.requests)
        self.tick(12)
        after = self.requests[requests_before:]
        self.assertEqual(len(self.posts), 1)
        self.assertNotIn(("GET", f"/api/issues/{ISSUE}/comments"), after)

    def test_skip_private_project_stale_source_and_untrusted_actor(self):
        self.project["visibility"] = "private"
        self.tick()
        self.project["visibility"] = "workspace"
        self.settings["since"] = (self.now - timedelta(minutes=1)).isoformat()
        self.tick()
        self.settings["since"] = self.cutover
        self.source["author_id"] = SUPPLIER
        self.source["attachments"][0]["uploader_id"] = SUPPLIER
        self.tick()
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])

    def test_skip_truncated_original_or_appointment_change(self):
        self.cut_comments.add(ISSUE)
        result = self.tick()
        self.assertEqual([item[0] for item in result["unknown"]], [ISSUE])
        self.appointment_read.assert_not_called()
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])
        self.cut_comments.clear()
        self.appointment_read.side_effect = [
            self.appointment, {**self.appointment, "generation": "b" * 32, "coordinator_id": SUPPLIER},
        ]
        result = self.tick()
        self.assertEqual([c["status"] for c in result["checks"]], ["deferred"])
        self.assertEqual(self.claims(), [])
        self.assertEqual(self.posts, [])
        self.appointment_read.side_effect = None
        self.tick(8)
        self.assertEqual(len(self.posts), 1)

    def test_stop_gate_between_claim_and_post_leaves_no_consumed_attempt(self):
        guard = Mock(side_effect=[True, True, False])
        result = self.tick(guard=guard)
        self.assertEqual([c["status"] for c in result["checks"]], ["deferred"])
        self.assertEqual(guard.call_count, 3)
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])
        self.assertEqual(self.reservation("status", result["checks"][0]["marker"].split(":")[1], "tencent"),
                         "absent")

        self.settings["mode"] = "drain"
        self.tick()
        self.assertEqual(self.posts, [])
        self.assertEqual(self.claims(), [])
