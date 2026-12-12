"""Streamable HTTP entry point for Multica's authenticated MCP tools."""

import json
import logging
import os
import sqlite3
from contextlib import asynccontextmanager

import uvicorn
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import DEFAULT_MAX_REQUEST_BODY_SIZE, RequestBodyLimitMiddleware
from mcp.types import CallToolResult, ListToolsResult, TextContent, Tool, ToolAnnotations
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from .auth import AuthError, GitHubOAuth
from .gateway import TOOL_CATALOG, Gateway, GatewayError
from .t5_reply_fence import T5ReplyFence
from .t5_routing import T5Routing, pending_replies

logger = logging.getLogger(__name__)


def build_app(gateway, tool_catalog, oauth, *, t5_reply_fence=None, t5_routing=None):
    """Bind the tool gateway and an identity verifier to the MCP transport."""
    if t5_routing is not None:
        if t5_reply_fence is None:
            raise ValueError("dynamic T5 routing requires the existing Worker OAuth policy")
        tool_catalog = [*tool_catalog, {
            "name": "get_t5_binding", "description": "Read the host's T5 binding and unresolved native reply counts.",
            "readOnly": True, "inputSchema": {
                "type": "object", "properties": {"job_id": {
                    "type": "string", "pattern": "^t5-[A-Za-z0-9._:-]{1,125}$"}},
                "required": ["job_id"], "additionalProperties": False,
            },
        }]
    tools = {}
    scopes = {}
    for record in tool_catalog:
        name = record["name"]
        read_only = record["readOnly"]
        if name in tools or type(read_only) is not bool:
            raise ValueError("MCP tools require unique names and a boolean readOnly setting")
        tools[name] = Tool(
            name=name,
            description=record["description"],
            inputSchema=record["inputSchema"],
            annotations=ToolAnnotations(readOnlyHint=read_only, openWorldHint=True),
        )
        scopes[name] = "read" if read_only else "write"

    def caller_for(context):
        request = context.request
        return getattr(request.state, "multica_caller", None) if request is not None else None

    def tool_result(result):
        return CallToolResult(
            content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False, allow_nan=False))],
            structuredContent=result,
            isError="error" in result,
        )

    def dispatch(caller, action, arguments, required):
        writer_rejected = {"error": {"code": "t5_reply_writer_rejected"}}
        if t5_routing is not None and action in {"reply_issue_thread", "get_t5_binding", "create_issue_wakeup"}:
            try:
                with t5_routing.read(t5_reply_fence) as (records, load_standard_grant):
                    if action == "get_t5_binding":
                        if caller.principal != t5_reply_fence.principal:
                            return {"error": {"code": "scope_unavailable"}}
                        binding = next((item for item in records if item.data["job_id"] == arguments.get("job_id")), None)
                        if binding is None:
                            return {"error": {"code": "scope_unavailable" if load_standard_grant is not None
                                              else "t5_binding_not_found"}}
                        configured, workspace = gateway._scope(caller.principal, binding.data["instance_id"],
                                                               binding.data["workspace_id"])
                        standard_grant = None
                        if not t5_routing.is_pilot(binding):
                            if load_standard_grant is not None:
                                standard_grant = load_standard_grant(binding)
                                allowed = standard_grant is not None
                            else:
                                allowed = binding.data["project_id"] in workspace.audit_thread_projects
                            if not allowed:
                                return {"error": {"code": "scope_unavailable"}}
                        if ("reply_issue_thread" not in configured.enabled_writes
                                and not (standard_grant and standard_grant.report_enabled)):
                            return {"error": {"code": "scope_unavailable"}}
                        if standard_grant is not None and standard_grant.delegated:
                            gateway.verify_t5_visibility(caller.principal, binding)
                            if not standard_grant.active():
                                return {"error": {"code": "t5_routing_unavailable"}}
                        return {"t5_binding": binding.receipt(),
                                "unresolved": pending_replies(gateway.state_dir, binding)}
                    binding = next((item for item in records if item.guards(arguments)), None)
                    if action == "create_issue_wakeup":
                        if binding is not None or not t5_reply_fence.allows(caller, action, arguments, write=True):
                            return writer_rejected
                        return gateway.call(caller.principal, action, arguments)
                    if binding is not None:
                        if (load_standard_grant is not None and binding.is_standard
                                and caller.principal != t5_reply_fence.principal):
                            return {"error": {"code": "scope_unavailable"}}
                        if not binding.allows(t5_reply_fence, caller, arguments):
                            return writer_rejected
                        is_pilot = t5_routing.is_pilot(binding)
                        if is_pilot and binding.data["mode"] != "managed":
                            return writer_rejected
                        standard_grant = None
                        if not is_pilot and load_standard_grant is not None:
                            standard_grant = load_standard_grant(binding)
                            if standard_grant is None or not standard_grant.relay_enabled:
                                return {"error": {"code": "scope_unavailable"}}
                            if standard_grant.delegated:
                                gateway.verify_t5_visibility(caller.principal, binding)
                        if any(pending_replies(gateway.state_dir, binding).values()):
                            return {"error": {"code": "t5_reply_pending_reconciliation"}}
                        return gateway.call(caller.principal, action, arguments, t5_binding=binding,
                                            allow_pilot_scope=is_pilot, standard_grant=standard_grant)
                    elif not t5_reply_fence.allows(caller, action, arguments, write=True):
                        return writer_rejected
                    # Keep the registry lock through the action claim, native attempt and receipt.
                    return gateway.call(caller.principal, action, arguments)
            except GatewayError:
                return {"error": {"code": "scope_unavailable"}}
            except (OSError, ValueError, sqlite3.Error):
                return {"error": {"code": "t5_routing_unavailable"}}
        if t5_reply_fence is not None and not t5_reply_fence.allows(
                caller, action, arguments, write=required == "write"):
            return writer_rejected
        return gateway.call(caller.principal, action, arguments)

    async def list_tools(context, _parameters):
        caller = caller_for(context)
        visible = [tool for name, tool in tools.items() if caller and scopes[name] in caller.scopes]
        if caller and t5_reply_fence is not None and t5_reply_fence.is_client(caller):
            visible = [tool for tool in visible if scopes[tool.name] == "read"
                       or (tool.name == "reply_issue_thread" and t5_reply_fence.is_writer(caller))]
        return ListToolsResult(tools=visible)

    async def call_tool(context, parameters):
        caller = caller_for(context)
        required = scopes.get(parameters.name)
        if caller is None:
            return tool_result({"error": {"code": "unauthenticated"}})
        if required is None:
            return tool_result({"error": {"code": "unknown_tool"}})
        if required not in caller.scopes:
            return tool_result({"error": {"code": "forbidden_scope"}})
        arguments = parameters.arguments or {}
        try:
            result = await run_in_threadpool(dispatch, caller, parameters.name, arguments, required)
            if (parameters.name == "list_instances" and "error" not in result
                    and t5_reply_fence is not None and t5_reply_fence.is_writer(caller)):
                result = {**result, "t5_writer": True}
            return tool_result(result)
        except Exception as exc:
            logger.error("MCP tool %s failed (%s)", parameters.name, type(exc).__name__)
            return tool_result({"error": {"code": "internal_error"}})

    server = Server("multica-backend", version="0.1.0", on_list_tools=list_tools, on_call_tool=call_tool)
    manager = StreamableHTTPSessionManager(server, stateless=True, json_response=True)

    class Endpoint:
        async def __call__(self, scope, receive, send):
            headers = Headers(scope=scope)
            origins = headers.getlist("origin")
            if origins and origins != [oauth.public_origin]:
                response = JSONResponse({"error": {"code": "forbidden_origin"}}, 403)
                return await response(scope, receive, send)
            authorization = headers.getlist("authorization")
            try:
                caller = await oauth.authenticate(authorization[0] if len(authorization) == 1 else None)
            except AuthError as exc:
                challenge = {"WWW-Authenticate": oauth.challenge} if exc.status == 401 else None
                response = JSONResponse({"error": {"code": exc.code}}, exc.status, headers=challenge)
                return await response(scope, receive, send)
            if scope["method"] != "POST":
                # Stateless JSON exchanges do not expose an independent SSE stream or session deletion.
                return await Response(status_code=405, headers={"Allow": "POST"})(scope, receive, send)
            scope = {**scope, "state": {**scope.get("state", {}), "multica_caller": caller}}
            await manager.handle_request(scope, receive, send)

    @asynccontextmanager
    async def lifespan(_app):
        async with manager.run():
            yield

    async def health(_request):
        return JSONResponse({"status": "ok"})

    return Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Route("/mcp", Endpoint(), methods=["GET", "POST", "DELETE"]),
            *oauth.routes,
        ],
        lifespan=lifespan,
        middleware=[
            Middleware(
                TrustedHostMiddleware,
                allowed_hosts=[oauth.public_host, "127.0.0.1", "localhost"],
                www_redirect=False,
            ),
            Middleware(RequestBodyLimitMiddleware, max_body_size=DEFAULT_MAX_REQUEST_BODY_SIZE),
        ],
    )


def create_app():
    oauth = GitHubOAuth.from_env()
    return build_app(Gateway.from_env(), TOOL_CATALOG, oauth, t5_reply_fence=T5ReplyFence.from_env(),
                     t5_routing=T5Routing.from_env())


def main():
    port = int(os.getenv("MULTICA_MCP_PORT", "8770"))
    uvicorn.run(
        create_app(),
        host="127.0.0.1",
        port=port,
        workers=1,
        access_log=False,
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
