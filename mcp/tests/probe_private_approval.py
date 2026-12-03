"""Probe approval MCP readback and the existing Multica return route in isolation."""

import argparse
import asyncio
import json
import os
from contextlib import AsyncExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlsplit
from uuid import NAMESPACE_URL, UUID, uuid5

from decision_service.dot_poll import acknowledgement, matching_delivery
from jsonschema import Draft202012Validator

from multica_backend.gateway import Gateway, Instance, TOOL_CATALOG, Workspace
from test_audit_thread import READ, ROOT, row
from test_native_operations import AGENT, AUTH, PROJECT, USER, fixture, issue_row, project_row, writes


OPEN = "open_approval_request"
REPLY = "record_approval_reply"
GET = "get_approval_request"
BINDING = {"project_id", "request_id"}
REQUIRED = {
    OPEN: BINDING | {"issue_ref", "scope"},
    REPLY: BINDING | {"decision", "approver_id", "reply_ref"},
    GET: BINDING,
}
ORIGINAL = {"project_id": PROJECT, "request_id": str(UUID(int=590)),
            "issue_ref": f"https://multica-fixture.invalid/fixture/issues/{READ['issue_id']}#comment-{ROOT}",
            "scope": "隔离样本，原词与参数保持，probe-v1，仅补录一次"}
ANSWER = {"decision": "approved", "approver_id": USER, "reply_ref": "fixture-chat/message-1",
          "attested_by": "decision-fixture-g8"}
TARGET = {"instance_id": "fixture", "web_origin": "https://multica-fixture.invalid", "workspace_slug": "fixture",
          **READ, "parent_id": ROOT, "target_id": AGENT}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def evidence(step, payload):
    print(json.dumps({"step": step, "payload": payload}, ensure_ascii=False), flush=True)


def require_fields(value, expected):
    require(isinstance(value, dict), "expected an object receipt")
    for field, item in expected.items():
        require(value.get(field) == item, f"receipt differs at {field}")


async def decision_probe(args, original):
    import httpx2
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from mcp.types import PaginatedRequestParams

    url = urlsplit(args.url)
    require(url.scheme == "http" and url.netloc == f"127.0.0.1:{url.port}" and url.port
            and url.path == "/mcp" and not url.query and not url.fragment,
            "the probe requires a loopback HTTP Decision Service /mcp URL")
    tokens = [os.environ.get(name, "") for name in ("APPROVAL_PROBE_G8_TOKEN", "APPROVAL_PROBE_READER_TOKEN")]
    require(all(token and all(33 <= ord(char) <= 126 for char in token) for token in tokens)
            and tokens[0] != tokens[1], "provide distinct isolated writer and reader tokens")
    identity = {field: original[field] for field in BINDING}
    answer = {**identity, "decision": args.decision, "approver_id": args.approver_id, "reply_ref": args.reply_ref}
    expected = {**original, **answer, "status": args.decision, "attested_by": args.attested_by}

    async with AsyncExitStack() as stack:
        async def connect(token):
            client = await stack.enter_async_context(httpx2.AsyncClient(
                headers={"Authorization": "Bearer " + token}, follow_redirects=False, trust_env=False, timeout=10))
            read, write = await stack.enter_async_context(streamable_http_client(args.url, http_client=client))
            session = await stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            return session

        async def discover(session, required, name):
            catalog = {}
            cursor = None
            while True:
                page = await session.list_tools(params=PaginatedRequestParams(cursor=cursor))
                catalog.update({tool.name: tool.input_schema for tool in page.tools if tool.name in REQUIRED})
                cursor = page.next_cursor
                if not cursor:
                    break
            evidence(name, catalog)
            require(required.keys() == catalog.keys(), "unexpected approval tools for this role")
            for tool, fields in required.items():
                require(fields <= set(catalog[tool].get("required", [])), f"missing required schema fields for {tool}")
            return catalog

        async def call(session, schema, name, label, payload):
            Draft202012Validator(schema[name]).validate(payload)
            result = await session.call_tool(name, payload)
            evidence(label, result.model_dump(mode="json", by_alias=True, exclude_none=True))
            body = result.structured_content
            require(not result.is_error and isinstance(body, dict) and "error" not in body, f"MCP call failed: {name}")
            return body

        writer, reader = [await connect(token) for token in tokens]
        writer_schema = await discover(writer, REQUIRED, "decision.g8.tools/list")
        reader_schema = await discover(reader, {GET: BINDING}, "decision.reader.tools/list")
        opened = await call(writer, writer_schema, OPEN, "decision.open", original)
        require_fields(opened, original)
        require(opened.get("status") in {"pending", args.decision}, "unexpected state on open or replay")
        readback = await call(writer, writer_schema, GET, "decision.recover_open", identity)
        require_fields(readback, original)
        if readback.get("status") == "pending":
            await call(writer, writer_schema, REPLY, "decision.reply", answer)
        else:
            require_fields(readback, expected)
        receipt = await call(reader, reader_schema, GET, "decision.reader.get", identity)
        require_fields(receipt, expected)
        replay = await call(writer, writer_schema, REPLY, "decision.same_reply_replay", answer)
        require(replay == receipt, "same reply did not replay the original receipt")
        with args.receipt_out.open("x", encoding="utf-8") as output:
            json.dump(receipt, output, ensure_ascii=False, indent=2)
            output.write("\n")


def native_target(original, target):
    require(isinstance(target, dict) and target.keys() == TARGET.keys(), "invalid fixture target fields")
    for field in ("workspace_id", "project_id", "issue_id", "thread_id", "parent_id", "target_id"):
        require(str(UUID(target[field])) == target[field], f"target needs a canonical UUID at {field}")
    origin = urlsplit(target["web_origin"])
    require(origin.scheme in {"http", "https"} and origin.hostname and not origin.username and not origin.password
            and not any((origin.path, origin.query, origin.fragment)), "invalid target web origin")
    require(target["project_id"] == original["project_id"], "target project differs from approval project")
    require(target["thread_id"] == target["parent_id"], "use the referenced comment as the fixture thread anchor")
    issue_ref = (f"{target['web_origin']}/{target['workspace_slug']}/issues/{target['issue_id']}"
                 f"#comment-{target['parent_id']}")
    require(original["issue_ref"] == issue_ref,
            "approval issue_ref differs from target instance, workspace, issue or parent comment")


def handoff_probe(original, approval, target):
    def approved(receipt):
        return (all(receipt.get(key) == value for key, value in original.items())
                and receipt.get("status") == receipt.get("decision") == "approved"
                and all(isinstance(receipt.get(key), str) and receipt[key].strip()
                        for key in ("approver_id", "reply_ref", "attested_by")))

    require(isinstance(approval, dict), "expected an approval object")
    require_fields(approval, original)
    require(approved(approval), "the return-route probe needs an approved receipt")
    native_target(original, target)
    instance, workspace, project, issue, root, parent, receiver = (
        target[field] for field in ("instance_id", "workspace_id", "project_id", "issue_id", "thread_id", "parent_id", "target_id"))
    handoff_id = str(uuid5(NAMESPACE_URL, f"g8-approval-probe:{project}:{original['request_id']}"))
    action, version = "review_approval", "probe-v1"
    ack = {"handoff_id": handoff_id, "action": action, "version": version, "next_step": "核对冻结范围与额度"}
    ack_text = "audit-handoff-accepted " + json.dumps(ack, ensure_ascii=False)
    body = "\n".join([*(f"{key} = {approval[key]}" for key in (*original, *ANSWER)),
                       "在本投递下直接回复并填写实际下一步", ack_text])
    scope = {"instance_id": instance, "workspace_id": workspace, "project_id": project, "issue_id": issue}
    read_args = {**scope, "thread_id": root}
    request = {**read_args, "parent_id": parent, "target_type": "agent", "target_id": receiver,
               "request_id": handoff_id, "content": body}
    principal = "multica-fixture-router"
    operations = {item["name"]: item["inputSchema"] for item in TOOL_CATALOG
                  if item["name"] in {"read_issue_thread", "reply_issue_thread"}}
    evidence("multica.gateway.catalog", operations)
    handoff = {"handoff_id": handoff_id, "action_id": action, "action_version": version, "body": body,
               "target": {"kind": "agent", "id": receiver}, "sender": {"kind": "member", "id": USER},
               "thread": {"parent_comment_id": parent}}

    def comment(comment_id, parent_id, **fields):
        return {**row(comment_id, parent_id, **fields), "issue_id": issue}

    comments = [comment(root, None)]
    delivered_id, accepted_id, wrong_author, wrong_parent = (
        str(uuid5(UUID(handoff_id), key)) for key in ("delivery", "acceptance", "wrong_author", "wrong_parent"))
    saved = {}

    def commit_then_disconnect(payload):
        require(payload["parent_id"] == parent, "native POST used another parent comment")
        saved.update(comment(delivered_id, parent, content=payload["content"]))
        comments.append(saved)
        return None

    notes = f"/api/issues/{issue}/comments"
    routes = {("GET", f"/api/projects/{project}"): project_row(project, workspace_id=workspace),
              ("GET", f"/api/issues/{issue}"): issue_row(id=issue, workspace_id=workspace, project_id=project),
              ("GET", f"/api/agents/{receiver}"): {"id": receiver, "workspace_id": workspace, "archived_at": None},
              ("GET", notes + "?" + urlencode({"thread": root, "tail": 50})): comments,
              ("POST", notes): commit_then_disconnect,
              ("GET", notes + "/idempotent?" + urlencode({"parent_id": parent, "type": "comment"})): lambda _: saved}
    with fixture(routes, workspace_id=workspace) as (adapter, calls, _), TemporaryDirectory() as directory:
        origin = f"http://127.0.0.1:{adapter()._http._port}"
        instances = {instance: Instance(origin, USER, AUTH, True, frozenset({principal}),
                     {workspace: Workspace(receiver, None, None, audit_thread_projects=frozenset({project}))},
                     frozenset({"reply_issue_thread"}))}

        def call(tool, label, arguments):
            Draft202012Validator(operations[tool]).validate(arguments)
            result = Gateway(instances, Path(directory)).call(principal, tool, arguments)
            evidence(label, result)
            require("error" not in result, f"Multica tool failed: {tool}")
            return result

        require_fields(call("read_issue_thread", "multica.original", read_args), {**read_args, "complete": True})
        for change in ({"status": "declined", "decision": "declined"}, {"project_id": "other-project"},
                       {"scope": "modified"}, {"issue_ref": "other-issue"}):
            require(not approved({**approval, **change}), "unsafe input reached the handoff gate")
        unknown = call("reply_issue_thread", "multica.reply_disconnect", request)
        require_fields(unknown, {**scope, "request_id": handoff_id, "status": "unknown"})
        candidate = call("read_issue_thread", "multica.thread_after_disconnect", read_args)
        require_fields(candidate, {**read_args, "complete": True})
        recovered = call("reply_issue_thread", "multica.same_id_recovery", request)
        require_fields(recovered, {**scope, "request_id": handoff_id, "status": "confirmed"})
        receipt = recovered["receipt"]
        require_fields(receipt, {"thread_id": root, "parent_id": parent, "target_id": receiver,
                                 "comment_id": delivered_id, "author_id": USER})
        matching_delivery(candidate["comments"], handoff, delivered_id)
        require(acknowledgement(candidate["comments"], handoff, delivered_id) is None, "delivery counted as acceptance")
        comments.extend([comment(wrong_author, delivered_id, content=ack_text),
                         comment(wrong_parent, parent, author_type="agent", author_id=receiver, content=ack_text)])
        decoys = call("read_issue_thread", "multica.nonmatching_acknowledgements", read_args)
        require(acknowledgement(decoys["comments"], handoff, delivered_id) is None,
                "wrong actor or parent counted as acceptance")
        comments.append(comment(accepted_id, delivered_id, author_type="agent", author_id=receiver, content=ack_text))
        thread = call("read_issue_thread", "multica.thread_with_fixture_acknowledgement", read_args)
        confirmed = acknowledgement(thread["comments"], handoff, delivered_id)
        require(confirmed is not None and confirmed[0]["id"] == accepted_id, "matching acknowledgement missing")
        require(len(writes(calls)) == 1, "recovery wrote a second native comment")
        evidence("multica.observations", {"native_posts": len(writes(calls)), "run_observed": False,
                                          "accepted_comment_id": confirmed[0]["id"], "next_step": confirmed[1]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    decision = commands.add_parser("decision")
    decision.add_argument("--url", required=True)
    decision.add_argument("--request", type=Path, required=True)
    decision.add_argument("--receipt-out", type=Path, required=True)
    decision.add_argument("--approver-id", required=True)
    decision.add_argument("--reply-ref", required=True)
    decision.add_argument("--attested-by", required=True)
    decision.add_argument("--decision", choices=("approved", "declined"), default="approved")
    handoff = commands.add_parser("handoff")
    handoff.add_argument("--request", type=Path)
    handoff.add_argument("--receipt", type=Path)
    handoff.add_argument("--target", type=Path)
    args = parser.parse_args()
    original = json.loads(args.request.read_text(encoding="utf-8")) if args.request else ORIGINAL
    require(isinstance(original, dict) and original.keys() == REQUIRED[OPEN] and
            all(isinstance(value, str) and value.strip() for value in original.values()), "invalid open request fixture")
    if args.command == "decision":
        require(not args.receipt_out.exists(), "pick a new receipt output file")
        asyncio.run(asyncio.wait_for(decision_probe(args, original), timeout=45))
    else:
        require(bool(args.request) == bool(args.receipt) == bool(args.target),
                "pass --request, --receipt and --target together, or use the built-in fixture")
        approval = json.loads(args.receipt.read_text(encoding="utf-8")) if args.receipt else {
            **original, **ANSWER, "status": "approved"}
        target = json.loads(args.target.read_text(encoding="utf-8")) if args.target else TARGET
        evidence("multica.input", {"approval_source": "receipt_file" if args.receipt else "fixture",
                                   "native_route": "loopback_fixture", "request": original, "target": target})
        handoff_probe(original, approval, target)


if __name__ == "__main__":
    main()
