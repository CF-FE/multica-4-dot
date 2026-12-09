"""Read the existing card and prepare the standard project registrar's arguments."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from .intake import prepare_live_standard, prepare_standard, read_standard_enrollment
from .managed import _uuid
from .observe import require, Unverified


_ORIGIN_GUIDANCE = {
    "forbidden_scope": "请现任项目经办沿原卡核实自己的项目可见性和登记资格，再沿原号重查。",
    "standard_before_eligibility": "原证据早于当前可核边界。请原项目经办沿原评论和原号查同一登记的归属。",
    "standard_origin_time_unverified": "请从原卡读回完整原评论和时点，再沿同一父评论核查。",
    "standard_origin_unavailable": "请核实经办身份的原卡读取权限和连接，再沿同一父评论查询。",
    "standard_enrollment_unverified": "请保留原经办和原号，待 Decision Service 返回可核授权后续办。",
    "standard_action_denied": "请由项目原经办沿对应业务入口继续，本次项目委托未涵盖该动作。",
    "inactive_issue": "请沿原项目核对原卡状态和仍有效的回程。",
    "inactive_project": "请交原项目协调人核对归档和未结事项归属。",
    "unavailable": "请保留原卡、原号和当前经办，待有效授权可核时再用同一入口查回。",
    "mcp_call_unconfirmed": "请保留原卡、原号和当前经办，待授权服务恢复后按同一入口查回。",
    "registrar_connection_unavailable": "请核实原经办的 Decision Service 连接，再沿原号查询。",
}


def native(workspace, *args):
    scope = ["--workspace-id", workspace] if workspace else []
    cmd = ["multica", *scope, *args, "--output", "json"]
    env = dict(os.environ)
    env.pop("DECISION_SERVICE_TOKEN", None)
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=45, check=True)
    if args[:3] == ("issue", "comment", "list"):
        require(not result.stderr.strip(), "thread_incomplete")
    return json.loads(result.stdout)


async def _read_card(card, workspace_id, read):
    require(isinstance(card, str) and (_uuid(card) or re.fullmatch(
        "[A-Za-z][A-Za-z0-9_-]{0,63}-[0-9]{1,18}", card)), "card")
    require(workspace_id is None or _uuid(workspace_id), "workspace")
    issue = await asyncio.to_thread(read, workspace_id, "issue", "get", card)
    require(isinstance(issue, dict) and _uuid(issue.get("id")) and _uuid(issue.get("workspace_id"))
            and _uuid(issue.get("project_id")) and card in (issue["id"], issue.get("identifier"))
            and (workspace_id is None or issue["workspace_id"] == workspace_id), "outside_project")
    require(issue.get("status") and issue["status"] not in ("done", "cancelled"), "inactive_issue")
    return issue


async def _read_origin(issue, parent, instance_id, read):
    workspace, project_id = issue["workspace_id"], issue["project_id"]
    project = await asyncio.to_thread(read, workspace, "project", "get", project_id)
    if parent is None:
        return project, issue, None
    require(_uuid(parent), "parent")
    rows = await asyncio.to_thread(read, workspace, "issue", "comment", "list", issue["id"], "--thread", parent)
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows), "thread_incomplete")
    # The CLI omits null deleted_at. The Worker independently reads the native thread.
    thread = dict(complete=True, workspace_id=workspace, project_id=project_id, issue_id=issue["id"],
                  instance_id=instance_id, thread_id=parent,
                  comments=[{"deleted_at": None, **row} for row in rows])
    return project, issue, thread


async def read_current_origin(*, workspace_id, issue_id, parent_id, instance_id, read=native):
    """Read the original card and direct parent using the registrar's Multica identity."""
    issue = await _read_card(issue_id, workspace_id, read)
    return await _read_origin(issue, parent_id, instance_id, read)


async def prepare_card(card, request=None, parent=None, *, decisions, workspace_id=None, read=native):
    issue = await _read_card(card, workspace_id, read)
    workspace, project_id = issue["workspace_id"], issue["project_id"]
    entry = await read_standard_enrollment(decisions, workspace_id=workspace, project_id=project_id,
                                           instance_id="tencent")
    project, issue, thread = await _read_origin(issue, parent, entry["instance_id"], read)
    result, delegation = await prepare_live_standard(request, entry, project, issue, decisions=decisions,
                                                     thread=thread, parent_id=parent)
    if delegation is not None:
        result["routing"] = {
            "source": "workspace", "delegation_id": delegation[0],
            "eligible_after": delegation[1].isoformat(), "status": "worker_cutover_unconfirmed",
            "next_step": ("保存唯一冻结行并按原父评论恢复登记参数。" if parent is None else
                          "由原项目经办沿原号登记、入箱。按原 job 查接管归属，缺回执交原协调人核对。"),
        }
    return result


async def preview_card(enrollments, card, request, *, workspace_id=None, read=native):
    """Inspect a legacy projection without producing approval or mailbox arguments."""
    issue = await _read_card(card, workspace_id, read)
    entry = enrollments.get(issue["project_id"]) if isinstance(enrollments, dict) else None
    require(isinstance(entry, dict), "standard_enrollment")
    project = await asyncio.to_thread(read, issue["workspace_id"], "project", "get", issue["project_id"])
    return {"preview": True, **prepare_standard(request, entry, project, issue)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("card")
    parser.add_argument("--workspace-id", help="Use this Multica workspace instead of the current one")
    parser.add_argument("--parent", help="Recover both calls from this saved direct parent")
    parser.add_argument("--preview", action="store_true", help="Preview an offline marker without write arguments")
    parser.add_argument("--enrollments", type=Path, help="Legacy projection, used only in preview")
    options = parser.parse_args()
    if options.preview != (options.enrollments is not None) or (options.preview and options.parent):
        parser.error("offline_projection_preview_only")

    async def run():
        request = None if options.parent else json.load(sys.stdin)
        if options.preview:
            return await preview_card(json.loads(options.enrollments.read_text()), options.card,
                                      request, workspace_id=options.workspace_id)
        try:
            from decision_service.dot_poll import PollError
            from .host import registrar_connection
        except ModuleNotFoundError as error:
            raise Unverified("registrar_runtime_unavailable") from error
        try:
            async with registrar_connection() as decisions:
                return await prepare_card(options.card, request, options.parent, decisions=decisions,
                                          workspace_id=options.workspace_id)
        except PollError as error:
            raise Unverified(str(error)) from error

    try:
        print(json.dumps(asyncio.run(run()), ensure_ascii=False, allow_nan=False))
    except (Unverified, ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        code = str(error) if isinstance(error, Unverified) else "original_card_unverified"
        guidance = _ORIGIN_GUIDANCE.get(code)
        parser.error(f"{code}。{guidance}" if guidance else code)
