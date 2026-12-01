"""Use Decision Service v1 over its configured Streamable HTTP MCP endpoint."""

import asyncio
from math import isfinite
from urllib.parse import urlsplit

from .decision import DecisionServiceError


_TOOL_ERRORS = {
    "invalid_request", "unauthenticated", "forbidden_scope", "not_found",
    "input_conflict", "request_in_progress", "revision_conflict", "unavailable",
}


class DecisionServiceMCP:
    """Synchronous port for the local CLI, using an already provisioned role bearer.

    The MCP SDK is required only when this adapter is called. No OAuth client is
    registered. The configured URL is the complete, exact MCP endpoint.
    """

    def __init__(self, mcp_url, bearer_token, *, caller_scope, timeout=45):
        if not isinstance(mcp_url, str):
            raise ValueError("invalid Decision Service MCP URL")
        try:
            target = urlsplit(mcp_url)
            port = target.port
        except ValueError:
            raise ValueError("invalid Decision Service MCP URL") from None
        local = target.hostname in ("localhost", "127.0.0.1", "::1")
        if ((target.scheme != "https" and not (target.scheme == "http" and local))
                or not target.hostname or port == 0 or target.username is not None
                or "?" in mcp_url or "#" in mcp_url
                or any(char.isspace() or char == "\\" for char in mcp_url)):
            raise ValueError("invalid Decision Service MCP URL")
        if (not isinstance(caller_scope, str) or not caller_scope.strip()
                or not isinstance(bearer_token, str) or not bearer_token
                or any(not 33 <= ord(char) <= 126 for char in bearer_token)):
            raise ValueError("Decision Service role and bearer required")
        if type(timeout) not in (int, float) or not isfinite(timeout) or timeout <= 0:
            raise ValueError("Decision Service MCP timeout must be positive and finite")
        self.caller_scope = caller_scope
        self._url = mcp_url
        self._local = local
        self._bearer_token = bearer_token
        self._timeout = timeout

    def evaluate(self, payload):
        return self._tool("evaluate_decision", payload)

    def get_decision(self, *, request_id=None, decision_id=None):
        if isinstance(request_id, str) and request_id.strip() and decision_id is None:
            return self._tool("get_decision", {"request_id": request_id})
        if isinstance(decision_id, str) and decision_id.strip() and request_id is None:
            return self._tool("get_decision", {"decision_id": decision_id})
        raise ValueError("provide one Decision Service identifier")

    def record_feedback(self, payload):
        return self._tool("record_decision_feedback", payload)

    def call(self, tool, arguments):
        """Expose the decoded v1 tool shape to the feedback port."""
        if tool not in ("get_decision", "record_decision_feedback"):
            raise ValueError("unknown Decision Service feedback tool")
        try:
            if tool == "get_decision":
                return self.get_decision(**arguments)
            return self.record_feedback(arguments)
        except DecisionServiceError as exc:
            if exc.code in ("timeout", "transport_error", "invalid_response", "http_error", "sdk_unavailable"):
                raise OSError(exc.code) from None
            return {"error": {"code": exc.code}}

    def _tool(self, name, arguments):
        try:
            response = asyncio.run(self._call_mcp(name, arguments))
        except ImportError:
            raise DecisionServiceError("sdk_unavailable") from None
        body = response.structured_content
        if not isinstance(body, dict):
            raise DecisionServiceError("invalid_response")
        if response.is_error:
            error = body.get("error")
            code = error.get("code") if isinstance(error, dict) else None
            if isinstance(code, str) and code in _TOOL_ERRORS:
                raise DecisionServiceError(code, request_rejected=code in ("unauthenticated", "forbidden_scope"))
            raise DecisionServiceError("invalid_response")
        if "error" in body:
            raise DecisionServiceError("invalid_response")
        return body

    async def _call_mcp(self, name, arguments):
        import httpx2
        from mcp import ClientSession, types
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared.exceptions import MCPError

        try:
            endpoint = httpx2.URL(self._url)
        except httpx2.InvalidURL:
            raise DecisionServiceError("invalid_request") from None
        failed_post_status = None

        async def restrict_url(request):
            if request.url != endpoint:
                raise httpx2.RequestError("unexpected MCP request URL")

        async def observe_response(response):
            nonlocal failed_post_status
            if response.request.method == "POST" and response.status_code >= 300:
                failed_post_status = response.status_code

        failure = None
        result = None
        try:
            async with asyncio.timeout(self._timeout), httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {self._bearer_token}"},
                follow_redirects=False,
                max_redirects=0,  # The SDK uses this limit for its own redirects.
                timeout=self._timeout,
                trust_env=not self._local,
                event_hooks={"request": [restrict_url], "response": [observe_response]},
            ) as http:
                async with streamable_http_client(self._url, http_client=http) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await session.call_tool(name, arguments, allow_input_required=True,
                                                         allow_claimed=True)
        except* (TimeoutError, httpx2.TimeoutException):
            failure = "timeout"
        except* httpx2.RequestError:
            failure = failure or "transport_error"
        except* (MCPError, ValueError, RuntimeError) as exc:
            if exc.subgroup(lambda error: isinstance(error, MCPError)
                            and error.error.code == types.REQUEST_TIMEOUT):
                failure = "timeout"
            else:
                failure = failure or "invalid_response"

        if isinstance(result, types.CallToolResult) and failure is None:
            return result
        if failed_post_status is not None:
            # HTTP 404 identifies a missing route or transport session. Only a
            # structured v1 get_decision result can attest to decision not_found.
            code = {401: "unauthenticated", 403: "forbidden_scope",
                    503: "unavailable"}.get(failed_post_status, "http_error")
            raise DecisionServiceError(code, http_status=failed_post_status)
        raise DecisionServiceError(failure or "invalid_response")
