"""Read and advance the checklist stored in an original Multica Issue."""

import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory


START = "<!-- coordination-checklist -->"
END = "<!-- /coordination-checklist -->"
COLUMNS = ("ID", "交付项", "状态", "主责", "前置", "下一步或恢复条件", "依据")
STATES = ("待办", "待接", "在办", "等待", "完成", "后补")
EVIDENCE_STATES = {"在办", "完成", "后补"}
ID_PATTERN = r"[A-Za-z0-9][A-Za-z0-9_-]*"
FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


def visible_lines(lines):
    """Yield source lines outside Markdown fences with their original offsets."""
    fence = ""
    for index, original in enumerate(lines):
        line = original.rstrip("\r\n")
        match = FENCE.fullmatch(line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = ""
        elif match and (match[1].startswith("~") or "`" not in match[2]):
            fence = match[1]
        else:
            yield index, line


def read_cells(line):
    line = line.strip()
    if not line.startswith("|") or not line.endswith("|"):
        raise ValueError("清单每个条目应使用一行 Markdown 表格")
    cells = tuple(cell.strip() for cell in re.split(r"(?<!\\)\|", line[1:-1]))
    if len(cells) != len(COLUMNS):
        raise ValueError("清单表格应包含七列。正文中的竖线可写成全角 ｜")
    return cells


def value(cell):
    return "" if cell == "-" else cell


def parse(description):
    lines = description.splitlines(keepends=True)
    markers = list(visible_lines(lines))
    starts = [i for i, line in markers if line == START]
    ends = [i for i, line in markers if line == END]
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
        raise ValueError("原卡应有一份完整且唯一的推进清单")
    start, end = starts[0], ends[0]
    section = lines[start:end + 1]
    body = [(i, line.strip()) for i, line in enumerate(section[1:-1], 1) if line.strip()]
    if len(body) < 5 or body[0][1] != "### 推进清单" or not body[1][1].startswith("交付主责："):
        raise ValueError("清单需要标题、具名的交付主责、表头和至少一项")
    owner = value(body[1][1].removeprefix("交付主责：").strip())
    if not owner:
        raise ValueError("请填写本卡交付主责")
    table = body[2:]
    review = None
    if table[0][1].startswith("整卡送审："):
        candidate, divider, reviewer = table[0][1].removeprefix("整卡送审：").partition("｜")
        candidate, reviewer = value(candidate.strip()), value(reviewer.strip())
        if not divider or not candidate or not reviewer:
            raise ValueError("请填写同版送审候选和具名验收人")
        review = {"candidate": candidate, "reviewer": reviewer}
        table = table[1:]
    if (len(table) < 3 or read_cells(table[0][1]) != COLUMNS
            or not all(re.fullmatch(r":?-{3,}:?", cell) for cell in read_cells(table[1][1]))):
        raise ValueError("清单表头应使用约定字段和 Markdown 分隔行")

    items = {}
    for index, line in table[2:]:
        item_id, title, state, item_owner, depends, action, evidence = map(value, read_cells(line))
        if not re.fullmatch(ID_PATTERN, item_id) or item_id in items:
            raise ValueError(f"清单项 ID 无效或重复 {item_id!r}")
        if not title or state not in STATES:
            raise ValueError(f"{item_id} 缺少交付项或状态无效")
        if state != "完成" and not action:
            raise ValueError(f"{item_id} 缺少下一步或恢复条件")
        if state in EVIDENCE_STATES and not evidence:
            raise ValueError(f"{item_id} 处于{state}，需填写依据")
        requires = [key.strip() for key in re.split("[,，]", depends)] if depends else []
        if len(requires) != len(set(requires)):
            raise ValueError(f"{item_id} 存在重复前置项")
        effective_owner = item_owner or owner
        old_item = effective_owner + "\0" + section[index].strip()
        items[item_id] = dict(index=index, id=item_id, title=title, status=state,
                              owner=effective_owner, depends_on=requires,
                              next=action, evidence=evidence,
                              item_sha256=hashlib.sha256(old_item.encode("utf-8")).hexdigest())
    return section, owner, review, items


def evaluate(owner, review, items):
    """Compute readiness from recorded evidence and transitive prerequisites."""
    dependents = {key: [] for key in items}
    indegree = {}
    for key, item in items.items():
        requires = item["depends_on"]
        indegree[key] = len(requires)
        for dependency in requires:
            if dependency not in items:
                raise ValueError(f"{key} 引用了不存在的前置项 {dependency!r}")
            dependents[dependency].append(key)
    queue = deque(key for key, count in indegree.items() if count == 0)
    finished = set()
    checked = {}
    while queue:
        key = queue.popleft()
        item = items[key]
        blocked = [dependency for dependency in item["depends_on"] if dependency not in finished]
        if item["status"] == "完成" and not blocked:
            finished.add(key)
        checked[key] = {k: v for k, v in item.items() if k != "index"}
        checked[key]["unmet_dependencies"] = blocked
        for dependent in dependents[key]:
            indegree[dependent] -= 1
            if indegree[dependent] == 0:
                queue.append(dependent)
    if len(checked) != len(items):
        raise ValueError("清单前置形成循环，无法判定就绪项")
    ordered = [checked[key] for key in items]
    ready = [item["id"] for item in ordered if item["status"] == "待办" and not item["unmet_dependencies"]]
    delivery_ready = all(item["id"] in finished or item["status"] == "后补" for item in ordered)
    return dict(owner=owner, ready_item_ids=ready, items=ordered, delivery_items_ready=delivery_ready,
                review=review, review_ready=delivery_ready and review is not None)


def plan_update(description, item_id, expected, changes):
    section, owner, review, items = parse(description)
    evaluate(owner, review, items)
    if item_id not in items:
        raise ValueError(f"清单没有条目 {item_id}")
    item = items[item_id]
    index = item["index"]
    cells = list(read_cells(section[index]))
    columns = {"status": 2, "owner": 3, "next": 5, "evidence": 6}
    for name, new_value in changes.items():
        if "\r" in new_value or "\n" in new_value:
            raise ValueError("清单字段必须在同一行")
        cells[columns[name]] = new_value.strip()
    if cells == list(read_cells(section[index])):
        return None
    if item["item_sha256"] != expected:
        raise ValueError(f"{item_id} 的原行已变更，请读回后合并")
    if cells[2] != item["status"] and cells[2] in EVIDENCE_STATES and not value(changes.get("evidence", "").strip()):
        raise ValueError(f"{item_id} 转为{cells[2]}时请显式提供本次原件")
    modified = section.copy()
    ending = section[index][len(section[index].rstrip("\r\n")):]
    modified[index] = "| " + " | ".join(cells) + " |" + ending
    old, new = "".join(section), "".join(modified)
    _, owner, review, updated = parse(new)
    view = evaluate(owner, review, updated)
    target = next(row for row in view["items"] if row["id"] == item_id)
    if changes.get("status") in ("在办", "完成") and target["unmet_dependencies"]:
        raise ValueError(f"{item_id} 的前置项尚未齐备")
    return old, new, target["item_sha256"]


def read_issue(base, issue):
    cmd = [*base, "issue", "get", issue, "--output", "json"]
    result = json.loads(subprocess.check_output(cmd, timeout=30))
    if (not isinstance(result, dict) or not isinstance(result.get("id"), str)
            or not isinstance(result.get("description"), str)):
        raise ValueError("原卡读取未返回 Issue ID 及描述")
    return result


def update_issue(base, current, args, changes):
    update = plan_update(current["description"], args.item, args.expect, changes)
    if update is None:
        return "unchanged", current
    old, new, intended = update
    with TemporaryDirectory(prefix="multica-checklist-") as directory:
        old_path, new_path = Path(directory) / "old.md", Path(directory) / "new.md"
        old_path.write_bytes(old.encode("utf-8"))
        new_path.write_bytes(new.encode("utf-8"))
        cmd = [*base, "issue", "edit-description", current["id"], "--old-file", str(old_path),
               "--new-file", str(new_path), "--output", "json"]
        diagnostic = ""
        try:
            reply = subprocess.run(cmd, capture_output=True, timeout=30)
            written = reply.returncode == 0
            if not written:
                stderr = reply.stderr.decode("utf-8", errors="replace").strip().splitlines()
                diagnostic = f" CLI 退出码 {reply.returncode}。"
                if stderr:
                    diagnostic += " " + stderr[0][:240]
        except subprocess.TimeoutExpired:
            written = False
            diagnostic = " CLI 写入超时。"
    try:
        latest = read_issue(base, current["id"])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError(f"未能读回原卡，请沿本次原入口对账。{diagnostic}") from exc
    _, _, _, items = parse(latest["description"])
    if items.get(args.item, {}).get("item_sha256") == intended:
        return "updated" if written else "confirmed_after_readback", latest
    raise ValueError(f"未读回预期的清单行，请沿本次原入口对账。{diagnostic}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="读取并计算清单就绪项")
    source = inspect.add_mutually_exclusive_group(required=True)
    source.add_argument("--issue")
    source.add_argument("--description-file", type=Path)
    inspect.add_argument("--workspace-id")
    update = commands.add_parser("update", help="原生精准更新并读回一项")
    update.add_argument("--issue", required=True)
    update.add_argument("--workspace-id")
    update.add_argument("--item", required=True)
    update.add_argument("--expect", required=True, help="读取所得 item_sha256")
    update.add_argument("--status", choices=STATES)
    update.add_argument("--owner")
    update.add_argument("--next")
    update.add_argument("--evidence")
    args = parser.parse_args()
    base = [os.getenv("MULTICA_CLI_PATH") or "multica"]
    if args.workspace_id:
        base.extend(["--workspace-id", args.workspace_id])
    try:
        result = {}
        if args.issue:
            issue = read_issue(base, args.issue)
            if args.command == "update":
                changes = {key: getattr(args, key) for key in ("status", "owner", "next", "evidence")
                           if getattr(args, key) is not None}
                if not changes:
                    raise ValueError("请至少提供一个要更新的字段")
                result["update"], issue = update_issue(base, issue, args, changes)
            description = issue["description"]
            result.update(issue_id=issue["id"], identifier=issue.get("identifier"))
        else:
            description = args.description_file.read_bytes().decode("utf-8-sig")
        _, owner, review, items = parse(description)
        result.update(evaluate(owner, review, items))
        # Default JSON escaping keeps the receipt readable by Windows tools with
        # legacy console encodings, including through redirection.
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"推进清单处理失败 · {exc}")


if __name__ == "__main__":
    main()
