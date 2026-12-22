from datetime import datetime, timezone
from pathlib import Path
import json
import runpy
from tempfile import TemporaryDirectory
import unittest
import subprocess
from unittest.mock import Mock, patch

module = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                             "skills/workspace-coordination/scripts/continuation_scan.py"))
scan, inspect = module["scan"], module["inspect"]
TEXT = """<!-- coordination-checklist -->
### 推进清单
交付主责：甲
| ID | 交付项 | 状态 | 主责 | 前置 | 下一步或恢复条件 | 依据 |
| --- | --- | --- | --- | --- | --- | --- |
| a | 审核 | 在办 | - | - | 核收 | 帖 |
| b | 包 | 待办 | - | a | 交件 | - |
| c | 暂缓 | 等待 | - | - | 等决定 | - |
<!-- /coordination-checklist -->"""
CARD = dict(id="i", workspace_id="ws", project_id="p", identifier="A-5", revision=2,
            status_category="in_progress", description=TEXT)
AT = "2026-12-12T00:00:00Z"
NOTE = dict(issue_id="i", author_id="x", author_type="member", id="note",
            created_at=AT, content="/note new material")
RUN = dict(id="r", agent_id="lead", workspace_id="ws", issue_id="i",
           status="running", created_at=AT)
REVIEWER = "83979b71-364a-4790-a81e-662183c14880"


class RunProgress(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026,12,12,0,35,tzinfo=timezone.utc)
        self.messages = [dict(issue_id="i", task_id="r", seq=1, type="tool_use",
                              created_at=AT, call_id="t", input="private")]
        self.runs = [dict(RUN, supplement_comment_ids=["note"]), dict(RUN,id="q",status="queued")]

    def check(self):
        read = Mock(side_effect=[CARD,self.runs,self.messages,self.runs])
        return module["run_progress"](read,"ws","p","i","r",self.now)

    def test_queue_supplement_and_unfinished_tool_do_not_authorize_replay(self):
        initial = self.check()
        self.assertTrue(initial["read_only"])
        self.assertEqual(initial["open_tool_calls"],1)
        self.assertEqual(initial["same_agent_in_flight"],[["q","lead","queued"]])
        self.assertNotIn("private",str(initial))
        self.messages.append(dict(self.messages[0],seq=2,type="tool_result",output="secret"))
        result = self.check()
        self.assertEqual(result["open_tool_calls"],0)
        self.assertEqual(result["seconds_since_event"],2100)
        self.assertNotIn("secret",str(result))
        self.assertEqual(result["verify_supplements"],["note"])
        self.assertEqual(result["delivered_context"],[])
        current = inspect(CARD,"lead",self.runs,[],[NOTE],"r")["current_run"]
        self.assertEqual(current["received"],[])
        self.assertEqual(current["verify_supplements"],["note"])

    def test_wrong_or_incomplete_evidence(self):
        for change in (dict(seq=2),dict(output_truncated=True),dict(task_id="other"),
                       dict(issue_id="foreign"),dict(type="tool_result"),dict(restricted=True)):
            with patch.dict(self.messages[0],change),self.assertRaises(ValueError):
                self.check()
        with patch.dict(self.runs[0],workspace_id="other"),self.assertRaises(ValueError):
            self.check()
        read=Mock(side_effect=[CARD,self.runs,self.messages,[dict(RUN,status="completed")]])
        with self.assertRaises(ValueError):
            module["run_progress"](read,"ws","p","i","r",self.now)

    def test_capacity_is_not_inferred_from_silence(self):
        self.assertFalse(self.check()["model_capacity_reported"])
        self.messages = []
        self.runs[0].update(status="failed", attempt=1, wakeup_id="w",
                            error="Selected model is at capacity. private detail")
        self.runs[1].update(status="completed", attempt=2, wakeup_id="w")
        result = self.check()
        self.assertTrue(result["model_capacity_reported"])
        self.assertEqual(result["same_wakeup"], [["q","lead","completed"]])
        self.assertNotIn("private detail", str(result))


class ExternalWait(unittest.TestCase):
    now = datetime(2026, 12, 12, 1, tzinfo=timezone.utc)
    target = "https://github.com/org/project/issues/170"
    marker = "external-wait.v1 " + target
    post = dict(NOTE, author_type="agent", author_id="lead", content="/note\n" + marker + "\nwatch")
    rule = dict(RUN, id="watch", enabled=True, kind="every", mode="continuous",
                parent_comment_id="note", instruction=marker + "\nread only", interval_seconds=43200,
                max_fires=4, fire_count=0, next_fire_at="2026-12-12T13:00:00+00:00",
                expires_at="2026-12-14T02:00:00Z")

    def check(self, *rules):
        result = inspect(CARD, "lead", [], rules, [self.post], now=self.now,
                         source="note", external=("lead", self.target))
        self.assertEqual(result["external_waits"], [result["source"]["external_wait"]])
        self.assertNotIn(self.target, str(result))
        return result["external_waits"][0]["status"]

    def test_tier_checks_do_not_turn_existing_coverage_into_a_missing_rule(self):
        for tier, hours in (("production", 1), ("downstream", 4), ("ordinary", 12), ("observation", 24)):
            for rule, match in ((dict(self.rule, interval_seconds=hours * 3600), True),
                                (dict(self.rule, interval_seconds=7200), False),
                                (dict(self.rule, kind="at", mode="once"), None)):
                report = inspect(CARD, "lead", [], [rule], [self.post], now=self.now,
                                 source="note", external=("lead", self.target, tier))
                wait = report["source"]["external_wait"]
                self.assertEqual(wait["status"], "scheduled")
                self.assertEqual(wait["expected_interval_seconds"], hours * 3600)
                self.assertIs(wait["rules"][0]["cadence_matches"], match)

    def test_bounded_and_once(self):
        self.assertEqual(self.check(self.rule), "scheduled")
        self.assertEqual(self.check(dict(self.rule, kind="at", mode="once",
                                         max_fires=None, expires_at=None)), "scheduled")
        self.assertEqual(self.check(), "not_found")
        self.assertEqual(self.check(dict(self.rule, instruction=self.marker+"0")), "not_found")

    def test_ambiguous_unsafe_due_and_in_flight_require_reconciliation(self):
        for patch in (dict(max_fires=None), dict(max_fires=5), dict(interval_seconds=60),
                      dict(expires_at=None), dict(expires_at="2026-12-12T12:00:00Z"),
                      dict(next_fire_at=AT), dict(next_fire_at=None), dict(last_error="failed"),
                      dict(parent_comment_id="other"), dict(agent_id="wrong"), dict(kind="cron"),
                      dict(last_task_status="queued", enabled=False), dict(last_task_id="unverified")):
            with self.subTest(patch=patch):
                self.assertEqual(self.check(dict(self.rule, **patch)), "reconcile")
        self.assertEqual(self.check(self.rule, dict(self.rule, id="other")), "reconcile")

    def test_history_is_not_coverage(self):
        for patch in (dict(enabled=False), dict(expires_at=AT), dict(fire_count=4),
                      dict(paused_reason="paused"), dict(kind="at", mode="once", fire_count=1)):
            self.assertEqual(self.check(dict(self.rule, **patch)), "history_only")
        self.assertEqual(self.check(self.rule, dict(self.rule, id="old", enabled=False)), "scheduled")

    def test_stopped_issue_does_not_recommend_continuation(self):
        for card in (dict(CARD, status_category="done"), dict(CARD, archived_at=AT)):
            report = inspect(card, "lead", [], [self.rule], [self.post], now=self.now)
            self.assertEqual(report["external_waits"][0]["status"], "inactive_issue")

    def test_links_and_quotes_are_not_implicit_waits(self):
        for post in (dict(self.post, content=self.target), dict(self.post, deleted_at=AT),
                     dict(self.post, content="/note\n> "+self.marker), dict(self.post, author_type="member")):
            self.assertNotIn("external_waits", inspect(CARD, "lead", [], [], [post], now=self.now))


class Scan(unittest.TestCase):
    def test_old_cli_fallback_only_for_unsupported_fields(self):
        uid = "00000000-0000-4000-8000-000000000001"
        def probe(read, *args, **kwargs):
            read("issue", "get", uid, "--fields", module["ISSUE_FIELDS"])
            return {"unknown": []}
        args = ["scan", "--project", uid, "--workspace-id", uid]
        for error, code in [("unknown flag: --fields", 0), ("permission denied", 2)]:
            fail = subprocess.CalledProcessError(1, "multica", stderr=error)
            ok = subprocess.CompletedProcess([], 0, "{}", "")
            with patch.dict(module["main"].__globals__, scan=probe), patch("sys.argv", args), \
                    patch.dict("os.environ", {}, clear=True), patch("builtins.print"), \
                    patch("subprocess.run", side_effect=[fail, ok]) as run:
                self.assertEqual(module["main"](), code)
                self.assertEqual(run.call_count, 1 if code else 2)
                if not code:
                    self.assertNotIn("--fields", run.call_args.args[0])

    def test_question_discussion_is_not_an_answer(self):
        q = dict(NOTE, id="q", author_type="agent", author_id="old", question={"title":"private"}, content="选版")
        reply = dict(NOTE, parent_id="q", content="同意")
        def state():
            s = inspect(dict(CARD, assignee_id="new"), "lead", [], [], [q, reply])
            self.assertEqual(s["assignee_id"], "new")
            item, = s["verify_questions"]
            self.assertEqual(item["asker"], "old")
            self.assertNotIn("private", str(s))
            return item["state"]
        self.assertEqual(state(), "open")
        q["question_answer_comment_id"] = "note"
        self.assertEqual(state(), "unknown")
        reply["question_answer"] = {"choice": "a"}
        self.assertEqual(state(), "verify_answer")
        old = dict(RUN, agent_id="old", trigger_comment_id="note")
        result = inspect(dict(CARD, assignee_id="new"), "lead", [old], [], [q, reply])
        item, = result["verify_questions"]
        self.assertEqual(item["receipt"]["delivery"], [["r", "old", "running"]])
        self.assertEqual(item["respondent"], "x")
        self.assertNotIn("note", [r["id"] for r in result.get("check_returns", [])])
        reply["deleted_at"] = AT
        self.assertEqual(state(), "unknown")

    def test_ready_does_not_override_issue_wait(self):
        card = dict(CARD, description=TEXT.replace("在办", "待办"))
        self.assertEqual(inspect(card, "lead", [], [], [])["ready"], ["a"])
        for change in [dict(status="blocked"), dict(status="backlog"), dict(blocked_count=1)]:
            s = inspect(dict(card, **change), "lead", [], [], [])
            self.assertEqual(s["ready"], [])
            self.assertIn("c", s["verify_progress"])
            self.assertIn("hold", s)

    def test_task_id_from_active_session_only(self):
        task_id = module["native_task_id"]
        self.assertEqual(task_id({"MULTICA_TASK_ID": REVIEWER}), REVIEWER)
        with TemporaryDirectory() as folder:
            overlay = Path(folder).resolve() / "session.json"
            env = {"MULTICA_TASK_ENV_FILE": str(overlay)}
            data = {"active": True, "env": {"MULTICA_TASK_ID": REVIEWER, "MULTICA_AGENT_ID": "ignore"}}
            overlay.write_text(json.dumps(data))
            self.assertEqual(task_id(env), REVIEWER)
            self.assertNotIn("MULTICA_AGENT_ID", env)
            with self.assertRaises(ValueError):
                task_id(dict(env, MULTICA_TASK_ID="stale"))
            for change in (dict(active=False), dict(env={}), dict(env=None)):
                overlay.write_text(json.dumps(dict(data, **change)))
                with self.assertRaises(ValueError):
                    task_id(env)
            with self.assertRaises(ValueError):
                task_id({"MULTICA_TASK_ENV_FILE": "relative"})

    def test_project_lead_check_is_current_and_bound_to_the_run(self):
        project = dict(id="p", workspace_id="ws", lead_type="agent", lead_id="lead", archived_at=None)

        def read(kind, verb, *args):
            return {"project": project, "get": CARD, "runs": [RUN]}.get(
                "project" if kind == "project" else verb, [])

        def check(**changes):
            args = dict(ws="ws", project="p", issue="i", actor="lead", current="r", require_lead=True)
            return scan(read, **dict(args, **changes))

        self.assertTrue(check()["cards"][0]["current_run"]["project_lead"])
        for change in (dict(actor=None), dict(actor="other"), dict(issue=None),
                       dict(current=None), dict(project="other"), dict(ws="elsewhere")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(**change)
        self.assertTrue(check(current="stale")["unknown"])
        self.assertTrue(check(issue="foreign")["unknown"])
        project["lead_id"] = "successor"
        with self.assertRaises(ValueError):
            check()
        project.update(lead_id="lead", lead_type="member")
        with self.assertRaises(ValueError):
            check()

    def test_historical_source_is_not_a_current_grant(self):
        prior = dict(RUN, agent_id="former", status="completed")
        note = dict(NOTE, author_type="agent", author_id="former", source_task_id="r", revision=1)
        result = inspect(CARD, "new", [prior], [], [note], source="note")["source"]
        self.assertEqual(result["author_id"], "former")
        self.assertEqual(result["source_run"], "r")
        self.assertEqual(result["revision"], 1)
        self.assertNotIn("authorized", result)
        edited = dict(note, revision=2, content="replaced")
        updated = inspect(CARD, "new", [prior], [], [edited], source="note")["source"]
        self.assertNotEqual(updated["content_sha256"], result["content_sha256"])
        self.assertEqual(updated["revision"], 2)
        self.assertIsNone(inspect(CARD, "new", [RUN], [], [note], source="note")["source"]["source_run"])

    def test_lead_changes_before_readback(self):
        leaders = iter(["lead", "successor"])

        def read(kind, verb, *args):
            if kind == "project":
                return dict(id="p", workspace_id="ws", archived_at=None, lead_type="agent",
                            lead_id=next(leaders))
            return {"get": CARD, "runs": [RUN]}.get(verb, [])

        report = scan(read, "ws", "p", "i", "r", actor="lead", require_lead=True)
        self.assertFalse(report["cards"])
        self.assertTrue(report["unknown"])

    def test_release_check_finds_cited_member_note_outside_recent_replies(self):
        delivery = dict(NOTE, id=REVIEWER, content="候选 844d8390")
        source = dict(NOTE, id="ask", content="原交付 #comment-" + REVIEWER)
        receipt = dict(NOTE, id="receipt", content="/note 接手 ask 844d8390", revision=1)
        noise = [dict(receipt, id="other", author_id="other"),
                 dict(receipt, id="agent", author_type="agent"),
                 dict(receipt, id="deleted", deleted_at=AT),
                 dict(receipt, id="wrong", content="ask 91111111"),
                 dict(receipt, id="different", content="844d8390"),
                 dict(receipt, id="old", created_at="2026-12-11T22:00:00Z")]
        args = dict(source="ask", release=("x", "844d8390", datetime.fromisoformat("2026-12-12T01:00+00:00")))
        report = inspect(CARD, "lead", [], [], [source, delivery, receipt, *noise], **args)
        check = report["source"]["release"]
        self.assertEqual(check["next_check"], "verify_receipts")
        self.assertEqual([c["id"] for c in check["writer_comments"]], ["receipt"])
        self.assertNotIn("接手", str(report))
        with self.assertRaises(ValueError):
            inspect(CARD, "lead", [], [], [source, receipt], **args)

    def test_release_deadline_is_a_check_not_dispatch(self):
        now = datetime(2026, 12, 12, 1, tzinfo=timezone.utc)
        source = dict(NOTE, content="候选 844d8390")
        def check(at, *replies):
            return inspect(CARD, "lead", [RUN], [], [source, *replies], source="note",
                           release=("x", "844d8390", now), now=at)["source"]["release"]
        self.assertEqual(check(now.replace(hour=0))["next_check"], "wait")
        self.assertEqual(check(now)["next_check"], "reconcile_missing_receipt")
        replies = [dict(NOTE, parent_id="note", id=str(i), content="844d8390 待核") for i in range(6)]
        self.assertEqual(len(check(now, *replies)["writer_comments"]), 6)
        with self.assertRaises(ValueError):
            inspect(CARD, "lead", [], [], [source], source="note", release=("x", "abc", now))

    def test_ready_empty_with_work_and_wait(self):
        a = inspect(CARD, "lead", [], [], [NOTE])
        self.assertEqual([a[k] for k in ("ready", "in_progress", "blocked", "waiting")],
                         [[], ["a"], ["b"], ["c"]])
        self.assertEqual(a["verify_progress"], {"a": ["b"], "c": []})
        self.assertTrue(a["check_returns"][0]["note"])
        self.assertNotIn("material", str(a))

    def test_malformed_is_not_empty(self):
        bad = dict(CARD, description=TEXT.replace("在办", "未达标"))
        self.assertEqual(inspect(bad, "lead", [], [], [])["checklist"], "invalid")
        self.assertEqual(inspect(dict(CARD, description=""), "lead", [], [], [])["checklist"], "missing")

    def test_separate_threads_and_supplement(self):
        post = dict(NOTE, id="other", author_id="lead", author_type="agent",
                    parent_id="elsewhere", created_at="2026-12-12T00:01:00Z")
        elsewhere = dict(NOTE, id="elsewhere", author_id="lead", author_type="agent")
        run = dict(RUN, delivered_comment_ids=["note"], status="completed")
        a = inspect(CARD, "lead", [run], [], [post, NOTE, elsewhere])
        self.assertEqual(a["check_returns"][0]["linked"], ["r"])
        self.assertFalse(a["check_returns"][0]["owner_replies"])

    def test_exit_excludes_only_own_active_run(self):
        for state in ("running", "queued", "deferred", "dispatched", "waiting_local_directory"):
            other = dict(RUN, id="other", status=state)
            a = inspect(CARD, "lead", [RUN, other], [dict(RUN, id="rule", enabled=True)], [], "r")
            self.assertEqual(a["in_flight"], ["other"])
            self.assertEqual(a["verify_wakeups"], ["rule"])
        with self.assertRaises(ValueError):
            inspect(CARD, "new", [RUN], [], [], "r")

    def test_scope_and_unknown(self):
        for run in (dict(RUN, issue_id="else"), dict(RUN, status="future"),
                    dict(RUN, project_id="else"), dict(RUN, restricted=True)):
            with self.assertRaises(ValueError):
                inspect(CARD, "lead", [run], [], [])

    def test_old_source_can_be_selected_and_links_do_not_cross_threads(self):
        parent = dict(NOTE, id="parent")
        sibling = dict(NOTE, id="sibling", parent_id="parent", author_id="lead", author_type="agent")
        source = dict(NOTE, parent_id="parent", author_id=REVIEWER, author_type="agent",
                      source_task_id="review", content="/note continuation-return.v1\nApproved deliverable")
        reviewer = dict(RUN, id="review", agent_id=REVIEWER, status="completed", trigger_comment_id="parent")
        owner = dict(RUN, id="owner", status="completed", supplement_comment_ids=["sibling", "sibling"])
        rows = [dict(NOTE, id=f"arrival{i}", created_at="2026-12-12T01:00:00.123456789Z") for i in range(5)]
        a = inspect(CARD, "lead", [owner, reviewer], [], [parent, source, sibling, *rows], source="note")
        self.assertTrue(all(ref["id"] != "note" for ref in a["check_returns"]))
        self.assertEqual(a["source"]["source_run"], "review")
        self.assertTrue(a["source"]["marked_return"])
        self.assertEqual(a["source"]["owner_replies"], [])
        self.assertEqual(a["source"]["siblings"][0]["delivery"], [["owner", "lead", "completed"]])
        self.assertEqual(a["source"]["delivery"], [])
        self.assertNotIn("Approved deliverable", str(a))

    def test_current_reviewer_handoff_and_unknown_source(self):
        reviewer = dict(RUN, agent_id=REVIEWER, trigger_comment_id="note")
        output = dict(NOTE, id="out", parent_id="note", author_id=REVIEWER, author_type="agent",
                      source_task_id="r",
                      content="[@原岗位](mention://agent/3611affa-e26d-4524-88ab-808887083be8) 核收")
        silent = dict(output, id="silent", content="/note\n" + output["content"])
        quoted = dict(output, id="quoted", content="> " + output["content"])
        recorded = inspect(CARD, "lead", [reviewer], [], [NOTE, output, silent, quoted], "r", actor=REVIEWER)
        self.assertEqual(recorded["current_run"]["received"], ["note"])
        self.assertEqual([c["id"] for c in recorded["outgoing_handoffs"]], ["out"])
        with self.assertRaises(ValueError):
            inspect(CARD, "lead", [reviewer], [], [], "r", actor=REVIEWER)
        with self.assertRaises(ValueError):
            inspect(CARD, "lead", [reviewer], [], [NOTE], source="missing")

    def test_expired_spent_due_rules_and_pause(self):
        row = dict(RUN, enabled=True, parent_comment_id="note")
        rules = [dict(row, id="expired", expires_at=AT),
                 dict(row, id="spent", enabled=False, mode="once", fire_count=1,
                      last_task_id="historical", last_task_status="completed"),
                 dict(row, id="queued", enabled=False, last_task_id="still", last_task_status="queued"),
                 dict(row, id="unknown", enabled=False, last_task_id="pending"),
                 dict(row, id="due", next_fire_at=AT)]
        now = datetime(2026, 12, 12, 1, tzinfo=timezone.utc)
        a = inspect(dict(CARD, status_category="paused"), "lead", [], rules, [NOTE], source="note", now=now)
        self.assertEqual(a["ready"], [])
        self.assertEqual(a["hold"], "inactive_issue")
        self.assertEqual(a["verify_wakeups"], ["queued", "unknown", "due"])
        linked = {w["id"]: w["state"] for w in a["source"]["wakeups"]}
        self.assertEqual(linked, {"due": "due", "queued": "run_in_flight",
                                  "unknown": "unconfirmed_run", "spent": "spent"})
        self.assertEqual(a["source"]["earlier_wakeups"], 1)

    def test_member_lead_and_incomplete_comments(self):
        owner = dict(NOTE, id="member", author_id="member")
        visible = inspect(CARD, "member", [], [], [NOTE, owner], lead_type="member")
        self.assertEqual(visible["last_owner_comment"], "member")
        with self.assertRaises(ValueError):
            inspect(CARD, "member", [], [], [dict(NOTE, content_truncated=True)], lead_type="member")
        with self.assertRaises(ValueError):
            inspect(CARD, "member", [], [], [dict(NOTE, parent_id="missing")], lead_type="member")

    def test_paging_read_failure_does_not_hide_other_cards(self):
        def read(*args):
            self.assertIn(args[:2], {("project", "get"), ("issue", "list"), ("issue", "get"),
                                     ("issue", "runs"), ("issue", "wakeup"), ("issue", "comment")})
            if args[0] == "project":
                return dict(id="p", workspace_id="ws", lead_id="lead", lead_type="agent", archived_at=None)
            if args[1] == "list":
                offset = int(args[args.index("--offset")+1])
                return dict(issues=[dict(CARD, id="missing") if not offset else CARD],
                            offset=offset, total=2, has_more=offset == 0)
            if args[1] == "get":
                self.assertEqual(args[3:], ("--fields", module["ISSUE_FIELDS"]))
                if args[2] == "missing":
                    raise OSError()
                return CARD
            return []
        result = scan(read, "ws", "p")
        self.assertEqual(result["unknown"], [["missing", "OSError"]])
        self.assertEqual(result["cards"][0]["id"], "i")
        with self.assertRaises(ValueError):
            scan(read, "ws", "other")

    def test_progress_is_local_to_each_branch(self):
        text = TEXT.replace("<!-- /coordination-checklist -->", """| d | 可交 | 待办 | - | - | 交出 | - |
| e | 组装 | 等待 | - | b,c | 等上游 | - |
| f | 接收 | 待接 | - | - | 接回 | - |
<!-- /coordination-checklist -->""")
        summary = inspect(dict(CARD, description=text), "lead", [RUN], [], [])
        self.assertEqual(summary["verify_progress"], {"a": ["b"], "c": ["e"], "f": []})
        self.assertEqual(summary["in_flight"], ["r"])
        self.assertEqual(summary["ready"], ["d"])
        self.assertEqual(summary["blocked"], ["b", "e"])
        self.assertNotIn("等上游", str(summary))

    def test_progress_respects_holds_and_incomplete_records(self):
        for card in (dict(CARD, archived_at=AT), dict(CARD, status_category="paused"),
                     dict(CARD, description=""), dict(CARD, description=TEXT.replace("待办", "未知"))):
            self.assertNotIn("verify_progress", inspect(card, "lead", [], [], []))
