"""Advisory checks for the two explicit actions in the coordination Skill."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID


def instant(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("请输入 ISO 8601 时间") from exc
    if result.utcoffset() is None:
        raise argparse.ArgumentTypeError("复查时刻须含时区")
    return result


def handoff(body, recipient):
    if not recipient:
        return "提示：请具名接续人，并在普通回复中原生 @ 该人。"
    if body.lstrip().split(maxsplit=1)[:1] == ["/note"]:
        return "提示：当前为静默备注；需要交接时请使用普通回复。"
    mention = r"\[@[^\]\n]+\]\(mention://agent/" + re.escape(str(recipient)) + r"\)"
    if not re.search(mention, body):
        return "提示：拟发正文缺少所选接续人的原生 @。"
    return "正文已有目标岗位的原生提及。发送后按原评论核实接手。"


def recheck(rows, args):
    for row in rows:
        if (row["issue_id"] == str(args.issue) and row["parent_comment_id"] == str(args.parent)
                and row["agent_id"] == str(args.owner) and row["enabled"] is True
                and row["kind"] == "at" and row["mode"] == "once"
                and row["id"] != str(args.old_wakeup) and row.get("next_fire_at")
                and instant(row["next_fire_at"]) == args.at
                and args.action in (row.get("instruction") or "")):
            return "已读回同动作的有效定时唤醒 " + row["id"]
    return "提示：未匹配到新动作的定时唤醒。先核等义安排、原登记入口及已触发 Run；确认缺失再补建一次并读回。"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    reply = modes.add_parser("handoff")
    reply.add_argument("--recipient", type=UUID)
    reply.add_argument("--content-file", type=Path, required=True)
    check = modes.add_parser("recheck")
    for flag in ["issue", "parent", "owner"]:
        check.add_argument("--" + flag, type=UUID, required=True)
    check.add_argument("--at", type=instant, required=True)
    check.add_argument("--action", type=str.strip, required=True)
    check.add_argument("--old-wakeup", type=UUID)
    check.add_argument("--workspace-id", type=UUID)
    args = parser.parse_args()
    if args.mode == "handoff":
        print(handoff(args.content_file.read_text(encoding="utf-8-sig"), args.recipient))
        return
    if not args.action:
        parser.error("请输入可区分新旧动作的复查短语")
    cmd = [os.getenv("MULTICA_CLI_PATH") or "multica"]
    if args.workspace_id:
        cmd.extend(["--workspace-id", str(args.workspace_id)])
    cmd.extend(["issue", "wakeup", "list", str(args.issue), "--output", "json"])
    try:
        rows = json.loads(subprocess.check_output(cmd, timeout=30))
        if not isinstance(rows, list):
            raise ValueError("unexpected wakeup list")
        print(recheck(rows, args))
    except (OSError, subprocess.SubprocessError, KeyError, ValueError, TypeError,
            argparse.ArgumentTypeError) as exc:
        sys.exit(f"复查安排未能读回（{type(exc).__name__}），请沿原入口对账。")


if __name__ == "__main__":
    main()
