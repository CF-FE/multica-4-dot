"""Record and reconcile a project lead's result in the original Multica Issue."""

from dataclasses import dataclass
from datetime import datetime
import json
import os
import re
import subprocess

from .checkpoint import canonical


_KIND = "result_receipt"
_MARKER = "decision-loop-result-v1:"
_KNOWLEDGE = "/note decision-loop-knowledge-v1 "
_QUEUED = {"queued", "dispatched", "waiting_local_directory"}
_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class NativeReceiptError(ValueError):
    """The native identity, scope, or original evidence could not be verified."""


def _uuid(value):
    return isinstance(value, str) and _UUID.fullmatch(value) is not None


def _timestamp(value):
    if not isinstance(value, str):
        return False
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is not None
    except ValueError:
        return False


@dataclass(frozen=True)
class ReceiptContext:
    workspace_id: str
    issue_id: str
    agent_id: str
    run_id: str
    parent_id: str | None


class NativeMultica:
    """Use the existing CLI with the Daemon's task-scoped environment."""

    def __init__(self, *, executable=None, knowledge_roles=None, timeout=25):
        self.env = os.environ.copy()
        injected_cli = self.env.get("MULTICA_CLI_PATH")
        if executable is None and injected_cli and not os.path.isabs(injected_cli):
            raise NativeReceiptError("Injected Multica CLI path must be absolute")
        self.executable = executable or injected_cli or "multica"
        self.timeout = timeout
        self.knowledge_roles = dict(knowledge_roles or {})
        if any(not _uuid(workspace) or not _uuid(role) for workspace, role in self.knowledge_roles.items()):
            raise ValueError("Knowledge roles must bind workspace and Agent UUIDs")

    def _json(self, *args, expect, content=None):
        try:
            # The CLI removes one final LF from stdin. Bytes preserve UTF-8 and
            # line endings equally on Windows and Unix.
            payload = None if content is None else (content + "\n").encode("utf-8")
            result = subprocess.run([self.executable, *args, "--output", "json"], env=self.env,
                                    input=payload, capture_output=True,
                                    timeout=self.timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            raise NativeReceiptError(f"{args[0]} {args[1]} timed out") from exc
        except (OSError, UnicodeError) as exc:
            raise NativeReceiptError(f"{args[0]} {args[1]} could not run") from exc
        if result.returncode:
            raise NativeReceiptError(f"{args[0]} {args[1]} failed (exit {result.returncode})")
        if expect is list and any(marker in result.stderr.lower() for marker in
                                  (b"next thread cursor", b"next reply cursor", b"truncated")):
            raise NativeReceiptError(f"{args[0]} {args[1]} returned incomplete history")
        try:
            data = json.loads(result.stdout)
        except ValueError as exc:
            raise NativeReceiptError(f"{args[0]} {args[1]} invalid JSON") from exc
        if not isinstance(data, expect) or (expect is list and any(not isinstance(r, dict) for r in data)):
            raise NativeReceiptError(f"{args[0]} {args[1]} unexpected JSON shape")
        return data

    def bind(self, checkpoint):
        token = self.env.get("MULTICA_TOKEN", "")
        workspace, agent, task = [self.env.get(f"MULTICA_{key}_ID") for key in ("WORKSPACE", "AGENT", "TASK")]
        issue, project = checkpoint.issue_id, checkpoint.project_id
        if (not token.startswith("mat_") or len(token) == 4 or not self.env.get("MULTICA_SERVER_URL")
                or not all(map(_uuid, (workspace, agent, task, issue, project)))
                or workspace != checkpoint.workspace_id
                or checkpoint.caller_scope != f"multica-agent-{agent}"):
            raise NativeReceiptError("Original Multica Run identity required")
        card = self._json("issue", "get", issue, expect=dict)
        lead = self._json("project", "get", project, expect=dict)
        if (card.get("id") != issue or card.get("workspace_id") != workspace or card.get("project_id") != project
                or lead.get("id") != project or lead.get("workspace_id") != workspace
                or lead.get("lead_type") != "agent" or lead.get("lead_id") != agent):
            raise NativeReceiptError("Issue, project or project lead mismatch")
        context = ReceiptContext(workspace, issue, agent, task, None)
        runs = self.runs(context)
        current = [row for row in runs if row.get("id") == task and row.get("agent_id") == agent]
        if len(current) != 1 or current[0].get("status") != "running":
            raise NativeReceiptError("Original Run is not active on this Issue")
        parent = current[0].get("trigger_comment_id")
        if parent is not None and not _uuid(parent):
            raise NativeReceiptError("Original Run has an invalid trigger comment")
        return ReceiptContext(workspace, issue, agent, task, parent)

    def knowledge_admin(self, context):
        role = self.knowledge_roles.get(context.workspace_id)
        if role is None:
            from deployment.hindsight.knowledge_project_memory import ROLE, WORKSPACE

            if context.workspace_id == WORKSPACE:
                role = ROLE
        if role is None or role == context.agent_id:
            raise NativeReceiptError("No independent knowledge administrator registered for this workspace")
        agent = self._json("agent", "get", role, expect=dict)
        if (agent.get("id") != role or agent.get("workspace_id") != context.workspace_id
                or agent.get("archived_at") is not None or agent.get("status") == "archived"):
            raise NativeReceiptError("Registered knowledge administrator could not be verified")
        return role

    def runs(self, context):
        return _scoped_runs(context, self._json("issue", "runs", context.issue_id, expect=list))

    def comments(self, context):
        rows = self._json("issue", "comment", "list", context.issue_id, "--full", expect=list)
        if any(row.get("issue_id") != context.issue_id or not _uuid(row.get("id"))
               or "parent_id" not in row or row.get("folded_count", 0) or row.get("content_truncated")
               for row in rows) or len({r["id"] for r in rows}) != len(rows):
            raise NativeReceiptError("Incomplete original Issue comments")
        return rows

    def add_comment(self, context, key, content, steer_run_id=None):
        args = ["issue", "comment", "add", context.issue_id, "--content-stdin", "--idempotency-key", key]
        if context.parent_id is not None:
            args.extend(("--parent", context.parent_id))
        if steer_run_id is not None:
            args.extend(("--steer", steer_run_id))
        return self._json(*args, expect=dict, content=content)


def _scoped_runs(context, rows):
    if (any(row.get("issue_id") != context.issue_id or row.get("workspace_id") != context.workspace_id
            or not _uuid(row.get("id")) for row in rows) or len({r["id"] for r in rows}) != len(rows)):
        raise NativeReceiptError("Issue Run history does not match the original scope")
    return rows


def _report(report):
    required = {"action_id", "target_version", "outcome", "expected", "observed", "evidence_refs"}
    optional = {"decision_id", "share_case"}
    if not isinstance(report, dict) or not required <= report.keys() or report.keys() - required - optional:
        raise ValueError("Invalid result receipt fields")
    if report["outcome"] not in ("success", "failure", "unknown"):
        raise ValueError("Invalid result receipt outcome")
    if type(report.get("share_case", False)) is not bool:
        raise ValueError("share_case must be a boolean")
    refs = report["evidence_refs"]
    if not isinstance(refs, list):
        raise ValueError("evidence_refs must be an array")
    fields = [report[key] for key in ("action_id", "target_version", "expected")]
    for value in [*fields, *refs]:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Action, target version, expected result and evidence references must be nonempty strings")
    observed = report["observed"]
    if not isinstance(observed, str) or (report["outcome"] != "unknown" and (not observed.strip() or not refs)):
        raise ValueError("A confirmed outcome requires an observation and evidence references")
    if report.get("decision_id") is not None and not _uuid(report["decision_id"]):
        raise ValueError("Invalid decision_id")
    rendered = canonical(report)
    if "mention://" in rendered.lower() or any("\0" in v for v in [*fields, *refs, observed]):
        raise ValueError("Receipt data cannot contain native mentions or NUL")
    if len(rendered.encode("utf-8")) > 60 * 1024:
        raise ValueError("Result receipt exceeds the comment size limit")
    return {**report, "decision_id": report.get("decision_id"),
            "share_case": report["outcome"] == "success" and report.get("share_case", False)}


def _content(receipt_id, report, target):
    marker = f"`{_MARKER}{receipt_id}`"
    heading = "结果回执 · 已确认失败" if report["outcome"] == "failure" else "结果回执 · 已确认成功"
    if target is None:
        heading = "/note " + heading
    refs = "\n".join(f"- {ref}" for ref in report["evidence_refs"])
    body = (f"{heading}\n{marker}\n\n动作：{report['action_id']}\n目标版本：{report['target_version']}"
            f"\n预期：{report['expected']}\n实测：{report['observed']}\n证据：\n{refs}")
    if report.get("decision_id"):
        body += f"\n决策 ID：{report['decision_id']}"
    if target:
        action = "整理本次已证反例" if report["outcome"] == "failure" else "整理本次成功经验"
        body += f"\n\n[@知识管理员](mention://agent/{target}) 请沿原卡查重，{action}并回填案例引用。"
    return body


def _knowledge(target, comment, rows, runs, admission, steer_run_id):
    if target is None:
        return {"status": "not_requested"}
    target_runs = {r["id"]: r for r in runs if r.get("agent_id") == target}
    delivery = None
    triggered = [r for r in target_runs.values() if r.get("trigger_comment_id") == comment["id"]]
    for run in triggered:
        if _timestamp(run.get("started_at")):
            delivery = {"status": "delivered", "mode": "run", "run_id": run["id"], "started_at": run["started_at"]}
            break
    proven_runs = {r["id"] for r in triggered if _timestamp(r.get("started_at"))}
    supplements = comment.get("supplements") or []
    pending_supplement = False
    for supplement in supplements if isinstance(supplements, list) else []:
        if (not isinstance(supplement, dict) or not _uuid(supplement.get("task_id"))
                or supplement["task_id"] not in target_runs or supplement.get("agent_id", target) != target
                or steer_run_id not in (None, supplement["task_id"])):
            continue
        if supplement.get("status") == "delivered" and _timestamp(supplement.get("delivered_at")):
            run_id = supplement["task_id"]
            proven_runs.add(run_id)
            delivery = {"status": "delivered", "mode": "supplement", "run_id": run_id,
                        "delivered_at": supplement["delivered_at"]}
        else:
            pending_supplement = True

    if delivery is not None:
        replies = []
        for row in rows:
            content = row.get("content")
            source = row.get("source_task_id")
            if (not _uuid(source) or source not in proven_runs or row.get("author_type") != "agent"
                    or row.get("author_id") != target
                    or row.get("type") != "comment" or row.get("deleted_at") is not None
                    or not isinstance(content, str) or not content.startswith(_KNOWLEDGE)):
                continue
            source_run = target_runs[source]
            parent = row.get("parent_id")
            coalesced = source_run.get("coalesced_comment_ids") or []
            if (parent != source_run.get("trigger_comment_id")
                    and (not isinstance(coalesced, list) or parent not in coalesced)
                    and (source_run.get("trigger_comment_id") is not None or parent != comment["id"])):
                continue
            try:
                reply = json.loads(content[len(_KNOWLEDGE):].split("\n", 1)[0])
            except ValueError:
                continue
            if (isinstance(reply, dict) and reply.get("comment_id") == comment["id"]
                    and all(isinstance(reply.get(key), str) and reply[key].strip()
                            for key in ("bank_id", "document_id"))):
                replies.append({"comment_id": row["id"], "bank_id": reply["bank_id"],
                                "document_id": reply["document_id"]})
        if len(replies) == 1:
            return {**delivery, "status": "returned", "reply": replies[0]}
        return delivery

    if any(r.get("status") in _QUEUED for r in triggered) or admission in {"queued", "deferred", "coalesced"}:
        return {"status": "queued", "admission": admission}
    if pending_supplement or triggered or admission == "steered" or (steer_run_id is not None and admission is None):
        return {"status": "unknown", "admission": admission}
    return {"status": "mentioned", "admission": admission}


def result_receipt(checkpoint, multica, report, *, reconcile_only=False):
    """Register one confirmed outcome for this action/version, or leave it unknown."""
    report = _report(report)
    if report["outcome"] == "unknown":
        return {"status": "unknown", "outcome": "unknown", "knowledge": {"status": "not_requested"}}

    context = multica.bind(checkpoint)
    intent = canonical([report["action_id"], report["target_version"]])
    receipt_id, report = checkpoint.freeze(_KIND, intent, report)
    previous = checkpoint.load(_KIND, intent)
    handoff_required = report["outcome"] == "failure" or report["share_case"]
    target = (previous.get("knowledge_admin_id") if previous is not None else
              multica.knowledge_admin(context) if handoff_required else None)
    body = _content(receipt_id, report, target)
    result = {"receipt_id": receipt_id, "status": "unknown", "outcome": report["outcome"],
              "knowledge_admin_id": target, "comment_id": (previous or {}).get("comment_id"),
              "knowledge": {"status": "unknown" if target else "not_requested"},
              "admission": (previous or {}).get("admission"), "steer_run_id": (previous or {}).get("steer_run_id")}

    def reconcile(rows, runs):
        marker = f"`{_MARKER}{receipt_id}`"
        candidates = [r for r in rows if r.get("id") == result["comment_id"]
                      or (isinstance(r.get("content"), str) and marker in r["content"].splitlines()[:2])]
        if not candidates:
            return False
        run_by_id = {r["id"]: r for r in runs}
        row = candidates[0]
        task_id = row.get("source_task_id")
        source = run_by_id.get(task_id, {}) if _uuid(task_id) else {}
        if (len(candidates) != 1 or result["comment_id"] not in (None, row.get("id"))
                or row.get("content") != body or row.get("type") != "comment" or row.get("deleted_at") is not None
                or row.get("author_type") != "agent" or row.get("author_id") != context.agent_id
                or source.get("agent_id") != context.agent_id or row.get("parent_id") != source.get("trigger_comment_id")):
            raise NativeReceiptError("Original result comment could not be uniquely attributed")
        result.update(status="posted", comment_id=row["id"], source_run_id=source["id"],
                      knowledge=_knowledge(target, row, rows, runs, result["admission"], result["steer_run_id"]))
        return True

    rows, runs = multica.comments(context), multica.runs(context)
    if reconcile(rows, runs):
        checkpoint.save(_KIND, intent, result)
        return result
    if previous is not None or reconcile_only:
        result["reason"] = (previous or {}).get("reason", "original_comment_temporarily_unavailable")
        return result

    if context.parent_id is not None and not any(row["id"] == context.parent_id and row.get("deleted_at") is None
                                                 for row in rows):
        raise NativeReceiptError("Original Run trigger comment is missing")
    steer = [r["id"] for r in runs if target is not None and r.get("agent_id") == target
             and r.get("status") == "running" and r.get("can_supplement") is True]
    steer_run_id = steer[0] if len(steer) == 1 else None
    if not checkpoint.claim(_KIND, intent):
        result["reason"] = "original_comment_pending_reconciliation"
        return result
    result["steer_run_id"] = steer_run_id
    checkpoint.save(_KIND, intent, result)
    try:
        posted = multica.add_comment(context, receipt_id, body, steer_run_id)
        if (_uuid(posted.get("id")) and posted.get("issue_id") == context.issue_id
                and posted.get("source_task_id") == context.run_id and posted.get("content") == body):
            result["comment_id"] = posted["id"]
            outcomes = posted.get("trigger_outcomes") or []
            matches = [r.get("status") for r in outcomes if isinstance(r, dict)
                       and r.get("target_id") == target and r.get("target_type") == "agent"]
            if len(matches) == 1 and matches[0] in ("queued", "coalesced", "deferred", "blocked", "steered"):
                result["admission"] = matches[0]
    except NativeReceiptError as exc:
        result["reason"] = str(exc)

    # Never infer a dispatch from a successful comment POST. A lost response may
    # still have committed, so the original Issue is read even if the CLI failed.
    try:
        if reconcile(multica.comments(context), multica.runs(context)):
            result.pop("reason", None)
    except NativeReceiptError as exc:
        result["reason"] = str(exc)
    checkpoint.save(_KIND, intent, result)
    return result
