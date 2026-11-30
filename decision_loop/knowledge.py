"""Use one session of the installed restricted knowledge MCP for recall, retain and readback."""
import asyncio
import json
import os
from pathlib import Path

from .feedback import KnowledgeCasePort, publish_case, recall_cases
from .runtime import _was_delivered, native_note


def curate(runtime, data, call):
    bank = runtime.bank
    cp, ctx = runtime.checkpoint, runtime.context
    if not bank or ctx.agent_id != runtime.knowledge_id:
        raise ValueError("registered knowledge role and original project bank required")
    port = KnowledgeCasePort(cp.project_id, cp.issue_id, bank, call)
    source = data["comment_id"]
    rows = runtime.native.comments(ctx)
    if not _was_delivered(rows, source, {"id": ctx.run_id, "trigger_comment_id": ctx.parent_id}, ctx.agent_id):
        raise ValueError("case handoff was not delivered to this Run")
    project = runtime.native._json("project", "get", cp.project_id, expect=dict)
    origin = next(row for row in rows if row["id"] == source)
    if (project.get("id") != cp.project_id or project.get("workspace_id") != cp.workspace_id
            or project.get("lead_type") != "agent" or project.get("lead_id") != origin.get("author_id")
            or origin.get("author_type") != "agent" or origin.get("type") != "comment"
            or not origin.get("content", "").startswith(("结果回执 · 已确认失败\n`decision-loop-result-v1:",
                                                        "结果回执 · 已确认成功\n`decision-loop-result-v1:"))
            or f"mention://agent/{ctx.agent_id}" not in origin["content"]):
        raise ValueError("case handoff must be an explicit result receipt for this role")
    source_run = next((r for r in runtime.native.runs(ctx) if r.get("id") == origin.get("source_task_id")), None)
    if (not source_run or source_run.get("agent_id") != origin.get("author_id")
            or source_run.get("issue_id") != cp.issue_id):
        raise ValueError("original result receipt has no verified source Run")
    case = dict(data["case"], source_ref="multica:issue:" + cp.issue_id + "#comment-" + source)
    result = publish_case(cp, case, port)
    if result["status"] in ("already_covered", "confirmed"):
        note = {"comment_id": source, **result["case_ref"], "original_sha256": result["original_sha256"]}
        result = dict(result, receipt=native_note(runtime, "decision-loop-knowledge-v1",
                                                  case["intent_key"], note, parent=source))
    return result


async def with_knowledge_session(runtime, operation, data):
    # Load stdio dependencies only when opening the restricted knowledge session.
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    cfg = runtime.settings["knowledge_stdio"]
    command = Path(cfg["command"])
    script = Path(cfg["script"])
    if not (command.is_absolute() and script.is_absolute() and command.is_file() and script.is_file()):
        raise ValueError("configure the installed knowledge interpreter and restricted proxy")
    env = {k: v for k, v in os.environ.items() if k in {
        "MULTICA_WORKSPACE_ID", "MULTICA_AGENT_ID", "MULTICA_TASK_ID", "MULTICA_TOKEN", "MULTICA_CLI_PATH",
        "MULTICA_SERVER_URL", "PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "SystemRoot", "TEMP", "TMP",
        "LOCALAPPDATA", "APPDATA", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"}}
    params = StdioServerParameters(command=str(command), args=[str(script)], env=env)
    try:
        return await _dispatch(params, runtime, operation, data, stdio_client, ClientSession)
    except ExceptionGroup as exc:
        raise ValueError("restricted knowledge session failed; reconcile the original case operation") from exc


async def _dispatch(params, runtime, operation, data, stdio_client, client_session):
    async with stdio_client(params) as streams, client_session(*streams) as session:
        await asyncio.wait_for(session.initialize(), timeout=30)
        loop = asyncio.get_running_loop()

        async def invoke(name, args):
            response = (await session.call_tool(name, args)).model_dump(by_alias=True)
            if response.get("isError"):
                # Expose only the proxy's explicit missing-document signal.
                missing = f"Document '{args.get('document_id')}' not found"
                if name == "get_document" and any(
                    c.get("text", "") in (missing, f"Error calling tool 'get_document': {missing}")
                    for c in response["content"]
                ):
                    return {"error": missing}
                raise ValueError("restricted knowledge tool rejected " + name)
            obj = response.get("structuredContent")
            if obj is None:
                if len(response["content"]) != 1:
                    raise ValueError("knowledge tool response is incomplete")
                obj = json.loads(response["content"][0]["text"])
            if not isinstance(obj, dict):
                raise ValueError("knowledge tool response is not an object")
            return obj

        def call(name, args):
            return asyncio.run_coroutine_threadsafe(invoke(name, args), loop).result(timeout=65)

        if operation == "case":
            return await asyncio.to_thread(curate, runtime, data, call)
        if operation == "case-read":
            from hashlib import sha256
            target = {"bank_id": data.get("bank_id", runtime.bank), "document_id": data["document_id"]}
            doc = await invoke("get_document", target)
            if (doc.get("bank_id") != target["bank_id"] or doc.get("id") != target["document_id"]
                    or not isinstance(doc.get("original_text"), str)
                    or sha256(doc["original_text"].encode()).hexdigest() != doc.get("original_sha256")):
                raise ValueError("case original unavailable or digest mismatch")
            return doc
        cp = runtime.checkpoint
        port = KnowledgeCasePort(cp.project_id, cp.issue_id, runtime.bank, call)
        return await asyncio.to_thread(recall_cases, port, data.get("bank_id", runtime.bank), data["query"])
