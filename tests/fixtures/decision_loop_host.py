"""Isolated native CLI and restricted-MCP fixture. State is created by the test."""
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
STATE = Path.home() / ".multica" / "decision-loop" / "fixture.json"


def multica(args, state):
    op, sub = args[:2]
    if (op, sub) == ("issue", "get"):
        return state["issue"]
    if (op, sub) == ("project", "get"):
        return state["project"]
    if (op, sub) == ("agent", "get"):
        return {"id": args[2], "workspace_id": state["issue"]["workspace_id"]}
    if (op, sub) == ("issue", "runs"):
        return state["runs"]
    if (op, sub) != ("issue", "comment"):
        raise AssertionError(args[:2])
    if args[2] == "list":
        return state["comments"]
    assert args[2] == "add"
    key = args[args.index("--idempotency-key") + 1]
    saved = next((r for r in state["comments"] if r.get("key") == key), None)
    if saved:
        return saved
    text = sys.stdin.buffer.read().decode().removesuffix("\n")
    comment = {"id": str(uuid4()), "key": key, "type": "comment", "content": text,
               "issue_id": state["issue"]["id"], "author_type": "agent", "author_id": os.environ["MULTICA_AGENT_ID"],
               "source_task_id": os.environ["MULTICA_TASK_ID"],
               "created_at": f"2026-11-30T00:01:{1+len(state['comments']):02d}Z",
               "parent_id": args[args.index("--parent") + 1] if "--parent" in args else None}
    state["comments"].append(comment)
    if "mention://agent/" + state["knowledge"] in text:
        state["runs"].append({"id": str(uuid4()), "agent_id": state["knowledge"], "issue_id": state["issue"]["id"],
                              "workspace_id": state["issue"]["workspace_id"], "status": "running",
                              "started_at": comment["created_at"], "trigger_comment_id": comment["id"]})
    STATE.write_text(json.dumps(state))
    return comment


def memory_server():
    from fastmcp import FastMCP
    from deployment.hindsight.knowledge_project_memory import Scope, bind
    app = FastMCP("isolated restricted knowledge proxy")
    # This server uses the production tool definitions. Only native scope resolution
    # and the upstream Hindsight engine are test doubles.
    def scope():
        state = json.loads(STATE.read_text())
        assert state["knowledge"] == os.environ["MULTICA_AGENT_ID"]
        return Scope(state["issue"]["id"], state["project"]["id"], "test-bank")

    async def upstream(tool, args, timeout):
        state = json.loads(STATE.read_text())
        docs, ops = state["docs"], state["ops"]
        doc = args.get("document_id")
        if tool == "get_operation":
            op = args["operation_id"]
            return {"operation_id": op, "status": "completed" if op in ops else "not_found"}, False
        if tool == "get_document":
            return (docs[doc], False) if doc in docs else ({"error": f"Document '{doc}' not found"}, True)
        if tool == "recall":
            return {"results": [{"document_id": k, "text": v["original_text"]} for k, v in docs.items()]}, False
        assert tool == "retain" and args["bank_id"] == "test-bank"
        docs[doc] = {"id": doc, "bank_id": args["bank_id"], "original_text": args["content"],
                     "document_metadata": args["metadata"], "tags": args["tags"]}
        ops[args["operation_id"]] = doc
        STATE.write_text(json.dumps(state))
        return {"operation_id": args["operation_id"], "status": "accepted"}, False
    bind(app, scope, upstream)
    app.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    if len(sys.argv) == 1:
        memory_server()
    else:
        print(json.dumps(multica(sys.argv[1:], json.loads(STATE.read_text()))))
