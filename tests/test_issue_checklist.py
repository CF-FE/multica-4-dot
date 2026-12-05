from argparse import Namespace
from pathlib import Path
import runpy
import subprocess
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
CHECKLIST = runpy.run_path(str(ROOT / "skills/workspace-coordination/scripts/issue_checklist.py"))
START, END = CHECKLIST["START"], CHECKLIST["END"]
COLUMNS = CHECKLIST["COLUMNS"]
parse, evaluate = CHECKLIST["parse"], CHECKLIST["evaluate"]
plan_update, update_issue = CHECKLIST["plan_update"], CHECKLIST["update_issue"]


def make_issue(*rows, review="", eol="\n"):
    return eol.join((
        "原需求与授权",
        START,
        "### 推进清单",
        "交付主责：项目负责人",
        review,
        "| " + " | ".join(COLUMNS) + " |",
        "| " + " | ".join(["---"] * len(COLUMNS)) + " |",
        *rows,
        END,
        "其他协作者维护的资料",
    ))


def inspect(description):
    _, owner, review, items = parse(description)
    return evaluate(owner, review, items)


FIRST = "| source | 核收来源 | 待办 | - | - | 查原件 | - |"
SECOND = "| delivery | 导出交付 | 待办 | 交付员 | source | 用已验来源导出 | - |"
SOURCE_DONE = "| source | 核收来源 | 完成 | - | - | - | [原件](https://example.test/source) |"


class IssueChecklistTest(unittest.TestCase):
    def test_inherited_owner_and_dependency_ready_without_redispatch(self):
        desc = make_issue(FIRST, SECOND, "| queued | 按原卡接手 | 待接 | - | - | 核原 Run | - |",
                          "| waiting | 查等待条件 | 等待 | 外部人 | - | 获准后重读 | - |",
                          "| working | 接回结果 | 在办 | - | - | 同 Run 续办 | 原具名回执 |")
        state = inspect(desc)
        self.assertEqual(state["ready_item_ids"], ["source"])
        self.assertEqual(state["items"][0]["owner"], "项目负责人")
        self.assertEqual(state["items"][1]["owner"], "交付员")
        self.assertFalse(state["review_ready"])
        updated = inspect(desc.replace(FIRST, SOURCE_DONE))
        self.assertEqual(updated["ready_item_ids"], ["delivery"])

    def test_review_needs_recorded_candidate_and_clear_delivery_scope(self):
        state = inspect(make_issue(SOURCE_DONE))
        self.assertTrue(state["delivery_items_ready"])
        self.assertFalse(state["review_ready"])
        deferred = "| after | 后补验收 | 后补 | - | - | 指定时间跟进 | 原签认链接 |"
        desc = make_issue(SOURCE_DONE, deferred,
                          review="整卡送审：[交付 v1](https://example.test/archive)｜独立验收员")
        self.assertTrue(inspect(desc)["review_ready"])
        blocked = make_issue(deferred,
                             "| forwarding | 总卡收件 | 完成 | - | after | - | 原装配索引 |",
                             review="整卡送审：同版产品｜独立验收员")
        self.assertFalse(inspect(blocked)["review_ready"])

    def test_refuses_duplicate_items_cycles_missing_prerequisites_and_blank_evidence(self):
        for description in (
            make_issue(FIRST, FIRST),
            make_issue(SECOND),
            make_issue(FIRST.replace("| - | - | 查", "| - | delivery | 查"), SECOND),
            make_issue(SOURCE_DONE.replace("[原件](https://example.test/source)", "-")),
        ):
            with self.subTest(description=description):
                with self.assertRaises(ValueError):
                    inspect(description)

    def test_update_preserves_outside_content_and_replay_is_noop(self):
        original = make_issue(FIRST, SECOND, eol="\r\n")
        token = inspect(original)["items"][0]["item_sha256"]
        change = {"status": "完成", "next": "-", "evidence": "原核收回件"}
        old, new, new_token = plan_update(original, "source", token, change)
        updated = original.replace(old, new, 1)
        self.assertEqual(updated.splitlines()[0], "原需求与授权")
        self.assertTrue(updated.endswith(END + "\r\n其他协作者维护的资料"))
        self.assertEqual(inspect(updated)["ready_item_ids"], ["delivery"])
        self.assertNotEqual(token, new_token)
        self.assertIsNone(plan_update(updated, "source", token, change))
        with self.assertRaisesRegex(ValueError, "已变更"):
            plan_update(updated, "source", token, {"next": "过时交办"})

    def test_new_completion_requires_explicit_evidence_and_released_dependencies(self):
        desc = make_issue(FIRST, SECOND)
        token = inspect(desc)["items"][1]["item_sha256"]
        with self.assertRaisesRegex(ValueError, "显式提供"):
            plan_update(desc, "delivery", token, {"status": "完成"})
        with self.assertRaisesRegex(ValueError, "前置项"):
            plan_update(desc, "delivery", token, {"status": "在办", "evidence": "一个无关 Run"})

    def test_changing_inherited_owner_invalidates_old_item_token(self):
        desc = make_issue(FIRST)
        token = inspect(desc)["items"][0]["item_sha256"]
        updated = desc.replace("交付主责：项目负责人", "交付主责：新负责人")
        with self.assertRaisesRegex(ValueError, "已变更"):
            plan_update(updated, "source", token, {"next": "过时的原负责人办理"})

    def test_native_update_compares_whole_block_reconciles_ambiguous_response(self):
        original = make_issue(FIRST, SECOND)
        token = inspect(original)["items"][0]["item_sha256"]
        issue = {"id": "original-issue-id", "description": original}
        args = Namespace(item="source", expect=token)
        applied = {}

        def ambiguous(cmd, **kwargs):
            self.assertEqual(cmd[:4], ["multica", "issue", "edit-description", issue["id"]])
            old = Path(cmd[cmd.index("--old-file") + 1]).read_text()
            new = Path(cmd[cmd.index("--new-file") + 1]).read_text()
            self.assertIn(FIRST, old)
            self.assertIn(SECOND, old)
            self.assertNotIn("原需求与授权", old)
            applied["description"] = original.replace(old, new, 1) + "\n并发追加的材料"
            raise subprocess.TimeoutExpired(cmd, 30)

        changes = {"status": "完成", "next": "-", "evidence": "具名验收回件"}
        with patch("subprocess.run", side_effect=ambiguous) as write:
            with patch.dict(update_issue.__globals__, {"read_issue": lambda *_: {**issue, **applied}}):
                status, latest = update_issue(["multica"], issue, args, changes)
                self.assertEqual(status, "confirmed_after_readback")
                self.assertTrue(latest["description"].endswith("并发追加的材料"))
                status, _ = update_issue(["multica"], latest, args, changes)
                self.assertEqual(status, "unchanged")
        self.assertEqual(write.call_count, 1)

    def test_native_error_reports_diagnostic_without_replaying(self):
        original = make_issue(FIRST)
        issue = {"id": "original-issue-id", "description": original}
        args = Namespace(item="source", expect=inspect(original)["items"][0]["item_sha256"])
        result = subprocess.CompletedProcess([], 1, stderr=b"description changed\nextra")
        with patch("subprocess.run", return_value=result) as write:
            with patch.dict(update_issue.__globals__, {"read_issue": lambda *_: issue}):
                with self.assertRaisesRegex(ValueError, "description changed"):
                    update_issue(["multica"], issue, args, {"next": "新条件"})
        self.assertEqual(write.call_count, 1)


if __name__ == "__main__":
    unittest.main()
