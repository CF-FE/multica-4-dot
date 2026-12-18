"""Resolve ownership with the Run-injected CLI; configuration belongs to the host user."""
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import json
import os
from uuid import UUID

from .checkpoint import Checkpoint, canonical
from .receipt import NativeMultica, ReceiptContext, NativeReceiptError


@dataclass(frozen=True)
class Runtime:
    checkpoint: Checkpoint
    native: NativeMultica
    context: ReceiptContext
    settings: dict
    bank: str | None
    knowledge_id: str | None


class AssignedNative(NativeMultica):
    """Only used by the specialist command; never substitutes for the lead."""
    def bind(self, cp):
        card=self._json("issue","get",cp.issue_id,expect=dict)
        agent,task=self.env["MULTICA_AGENT_ID"],self.env["MULTICA_TASK_ID"]
        if (card.get("id")!=cp.issue_id or card.get("workspace_id")!=cp.workspace_id
                or card.get("project_id")!=cp.project_id or card.get("status")!="in_progress"
                or card.get("assignee_type")!="agent" or card.get("assignee_id")!=agent
                or cp.caller_scope!="multica-agent-"+agent):
            raise NativeReceiptError("current assignee required")
        active=self._json("issue","runs",cp.issue_id,"--active",expect=list)
        current,=[r for r in active if r["agent_id"]==agent and r["status"]=="running"]
        if current["id"]!=task or current["issue_id"]!=cp.issue_id or current["workspace_id"]!=cp.workspace_id:
            raise NativeReceiptError("wrong active native Run")
        return ReceiptContext(cp.workspace_id,cp.issue_id,agent,task,str(UUID(current["trigger_comment_id"])))


def attach_task(native):
    """Use the active Windows task file only in the CLI subprocess environment."""
    if native.env.get("MULTICA_TASK_ENV_FILE"):
        import guard_writer
        task, token = guard_writer.native_identity()
        if task != native.env["MULTICA_TASK_ID"]:
            raise NativeReceiptError("wrong worker task")
        native.env["MULTICA_TOKEN"] = token


def resolve(operation, issue_selector, checkpoint_id):
    directory = Path.home() / ".multica" / "decision-loop"
    cfg = json.loads((directory / "config.json").read_text(encoding="utf-8-sig"))
    workspace, agent, task = [
        str(UUID(os.environ[f"MULTICA_{key}_ID"])) for key in ("WORKSPACE", "AGENT", "TASK")]
    if not os.environ.get("MULTICA_TOKEN", "").startswith("mat_") and not (operation=="delegated" and os.getenv("MULTICA_TASK_ENV_FILE")):
        raise ValueError("an active Multica Run token is required")
    cli = Path(os.environ["MULTICA_CLI_PATH"])
    if not cli.is_absolute() or not cli.is_file():
        raise ValueError("invalid Run-injected CLI")
    route = cfg["workspaces"][workspace]
    if os.environ.get("MULTICA_SERVER_URL", "").rstrip("/") != route["server_url"].rstrip("/"):
        raise ValueError("Multica server does not match the host workspace configuration")
    knowledge_id = str(UUID(route["knowledge_agent_id"])) if route.get("knowledge_agent_id") else None
    if not issue_selector or issue_selector.startswith("-"):
        raise ValueError("supply the original Issue identifier or UUID")
    client = AssignedNative if operation=="delegated" else NativeMultica
    native = client(executable=str(cli), knowledge_roles={workspace: knowledge_id} if knowledge_id else None)
    if operation=="delegated":
        attach_task(native)
    card = native._json("issue", "get", issue_selector, expect=dict)
    if card.get("workspace_id") != workspace:
        raise ValueError("original Issue does not belong to this workspace")
    issue, project = (str(UUID(card[k])) for k in ("id", "project_id"))
    binding = route["projects"][project]
    cp = Checkpoint(directory / "state.sqlite3", workspace_id=workspace, project_id=project,
                    issue_id=issue, checkpoint_id=checkpoint_id, caller_scope="multica-agent-" + agent)
    if operation in ("case", "case-recall", "case-read"):
        if agent != knowledge_id:
            raise ValueError("case operations require the registered knowledge administrator")
        run_rows = native._json("issue", "runs", issue, "--active", expect=list)
        matches = [r for r in run_rows if r.get("id") == task and r.get("agent_id") == agent
                   and r.get("issue_id") == issue and r.get("workspace_id") == workspace
                   and r.get("status") == "running"]
        if len(matches) != 1 or "trigger_comment_id" not in matches[0]:
            raise ValueError("knowledge Run is not active on this Issue")
        ctx = ReceiptContext(workspace, issue, agent, task, matches[0]["trigger_comment_id"])
    else:
        ctx = native.bind(cp)
    return Runtime(cp, native, ctx, cfg, binding.get("bank_id"), knowledge_id)


def native_note(runtime, kind, key, data, *, parent=None, reconcile_only=False):
    """Use the original persisted note as the authority after a lost acknowledgement."""
    cp, api, ctx = runtime.checkpoint, runtime.native, runtime.context
    op, data = cp.freeze(kind, key, data)
    content = "/note " + kind + " " + canonical(data)
    if "mention://" in content.lower() or "\0" in content:
        raise ValueError("note fields cannot contain native mentions or NUL")
    def find():
        rows = api.comments(ctx)
        matches = [r for r in rows if r.get("content") == content and r.get("author_type") == "agent"
                   and r.get("author_id") == ctx.agent_id and r.get("issue_id") == ctx.issue_id
                   and r.get("type") == "comment" and not r.get("deleted_at")]
        if not matches:
            return None
        if len(matches) != 1:
            raise ValueError("ambiguous note; reconcile the original Issue")
        row = matches[0]
        runs = [r for r in api.runs(ctx) if r.get("id") == row.get("source_task_id")
                and r.get("agent_id") == ctx.agent_id]
        if len(runs) != 1 or row.get("parent_id") != runs[0].get("trigger_comment_id"):
            raise ValueError("unverified note provenance")
        # A steered knowledge Run can have a different native trigger thread.
        if parent is not None and not _was_delivered(rows, parent, runs[0], ctx.agent_id):
            raise ValueError("knowledge result not bound to the original handoff")
        datetime.fromisoformat(row["created_at"].replace("Z", "+00:00"))
        result = {"status": "posted", "comment_id": row["id"], "source_run_id": runs[0]["id"],
                  "observed_at": row["created_at"]}
        cp.save(kind, key, result)
        return result
    found = find()
    if found:
        return found
    if parent is not None and not _was_delivered(api.comments(ctx), parent,
            {"id": ctx.run_id, "trigger_comment_id": ctx.parent_id}, ctx.agent_id):
        raise ValueError("original handoff did not trigger or reach this Run")
    if not reconcile_only and cp.claim(kind, key):
        try:
            api.add_comment(ctx, op, content)
        except NativeReceiptError:
            pass  # A lost acknowledgement is resolved by the same native readback.
    return find() or {"status": "pending", "operation_id": op}


def _was_delivered(rows, parent, run, agent):
    source = next((r for r in rows if r.get("id") == parent and not r.get("deleted_at")), None)
    if source is None:
        return False
    return (run.get("trigger_comment_id") == parent or
            any(s.get("task_id") == run["id"] and s.get("agent_id", agent) == agent
                and s.get("status") == "delivered" and s.get("delivered_at")
                for s in source.get("supplements") or []))
