"""Optional macOS probe for the installed native Multica CLI and gateway.

From the repository root: PYTHONPATH=mcp python3 -B mcp/tests/probe_followup_cli.py
The CLI can reach only the loopback fixture port and uses synthetic credentials.
The fixture records HTTP requests and comments. It does not start Multica Runs.
Each case prints its observations before checking them. A mismatch exits nonzero.
"""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier, Lock, Thread
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5
import json
import shutil
import subprocess
import sys

from multica_backend.gateway import Gateway, Instance, Workspace
from test_audit_thread import ROOT, ROOT_PATH, WRITE, row
from test_native_operations import AGENT, AUTH, NOTE_PATH, PROJECT, REQUEST, RUN, USER, WS, fixture_routes


ACTION, PRINCIPAL = "reply_issue_thread", "original-router"
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
CLI_TASK_TOKEN = "mat_fixture_task_scoped"


def child_call(cli, directory, origin, port, content, key=None, *, fake_agent_run=False):
    policy = f'(version 1) (allow default) (deny network*) (allow network-outbound (remote ip "localhost:{port}"))'
    # An explicit egress sandbox, fresh CLI profile and allowlisted environment
    # prevent either local profile credentials or accidental external access.
    arguments = [
        SANDBOX_EXEC, "-p", policy, cli, "--profile", "isolation-" + uuid4().hex,
        "--server-url", origin, "--workspace-id", WS, "issue", "comment", "add", WRITE["issue_id"],
        "--parent", ROOT, "--content-stdin", "--output", "json",
    ]
    if key:
        arguments.extend(["--idempotency-key", key])
    allowed = {
        "PATH": "/usr/bin:/bin", "XDG_CONFIG_HOME": str(directory), "MULTICA_DEV_HOME": str(directory),
        "MULTICA_TOKEN": AUTH, "MULTICA_APP_URL": origin, "MULTICA_SERVER_URL": origin,
    }
    if fake_agent_run:
        allowed.update(MULTICA_TASK_ID=RUN, MULTICA_AGENT_ID=AGENT, MULTICA_WORKSPACE_ID=WS,
                       MULTICA_TOKEN=CLI_TASK_TOKEN)
    return subprocess.run(arguments, input=content, text=True, capture_output=True, env=allowed,
                          cwd=directory, timeout=10, check=False)


@contextmanager
def native_server(*, normalize_type=False):
    entries, requests, wires = {}, [], []
    lock = Lock()
    common = fixture_routes()

    class Backend(BaseHTTPRequestHandler):
        def serve_json(self):
            auth, workspace = self.headers.get("Authorization"), self.headers.get("X-Workspace-ID")
            size = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(size)) if size else None
            key = self.headers.get("Idempotency-Key")
            with lock:
                requests.append((self.command, self.path))
                if auth not in {"Bearer " + AUTH, "Bearer " + CLI_TASK_TOKEN}:
                    status, payload = 401, {"error": "fixture requires synthetic token"}
                elif self.command == "POST" and self.path == NOTE_PATH and workspace == WS:
                    prior = entries.get(key) if key else None
                    compared = {"type": "comment", **body} if normalize_type else body
                    if prior is not None and prior["body"] != compared:
                        status, payload = 409, {"error": "conflicting content"}
                    elif prior is not None:
                        status, payload = 200, prior["comment"]
                    else:
                        status = 200
                        layer = {"author_type": "agent", "author_id": AGENT} if auth == "Bearer " + CLI_TASK_TOKEN else {}
                        payload = row(str(UUID(int=400 + len(entries))), ROOT, content=body["content"], **layer)
                        entries[key or str(uuid4())] = {"body": compared, "comment": payload}
                    wires.append({"key": key, "body": body, "status": status,
                                  "comment_id": payload.get("id"), "fixture_credential_confirmed": True})
                elif self.command == "GET" and self.path == ROOT_PATH:
                    status, payload = 200, [row(ROOT, None), *(entry["comment"] for entry in entries.values())]
                elif (self.command, self.path) in common:
                    status, payload = 200, common[self.command, self.path]
                else:
                    status, payload = 404, {"error": "fixture path not found"}
            raw = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = serve_json

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Backend) as server:
        serving = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        serving.start()
        try:
            yield server.server_port, requests, wires, entries
        finally:
            server.shutdown()
            serving.join()


def run(cli, mode):
    normalize_type = mode == "same_native_key_normalized"
    with native_server(normalize_type=normalize_type) as (port, requests, wires, entries), TemporaryDirectory() as folder:
        directory = Path(folder)
        origin = f"http://127.0.0.1:{port}"
        gateway = Gateway({"fixture": Instance(origin, USER, AUTH, True, frozenset({PRINCIPAL}),
            {WS: Workspace(AGENT, None, None, audit_thread_projects=frozenset({PROJECT}))},
            frozenset({ACTION}))}, directory / "gateway")
        native_key = str(uuid5(NAMESPACE_URL, f"multica-audit:fixture:{WS}:{PRINCIPAL}:{REQUEST}"))
        cli_key = REQUEST if mode == "same_request_id" else native_key if mode.startswith("same_native_key") else None
        content = f"[@审计接手人](mention://agent/{AGENT})\n`audit-handoff:{REQUEST}:{native_key}`\n\n{WRITE['content']}"
        gate = Barrier(2, timeout=5)

        def cli_work():
            gate.wait()
            return child_call(cli, directory, origin, port, content, cli_key,
                              fake_agent_run=mode == "synthetic_agent_env")

        def gateway_work():
            gate.wait()
            return gateway.call(PRINCIPAL, ACTION, {"instance_id": "fixture", **WRITE})

        with ThreadPoolExecutor(max_workers=2) as workers:
            cli_future, gateway_future = workers.submit(cli_work), workers.submit(gateway_work)
            completed, result = cli_future.result(timeout=15), gateway_future.result(timeout=15)
        record = {"mode": mode, "expected_gateway_key": native_key, "cli_exit": completed.returncode,
                  "cli_stderr": completed.stderr.strip(), "gateway_status": result.get("status"),
                  "gateway_comment": result.get("receipt", {}).get("comment_id"),
                  "native_posts": wires, "comments": len(entries), "requests": requests}
        if completed.returncode == 0:
            record["cli_comment"] = json.loads(completed.stdout).get("id")
        return record


def verify(record):
    mode = record["mode"]

    def require(condition, detail):
        if not condition:
            raise AssertionError(f"{mode}: {detail}")

    posts = record["native_posts"]
    require(len(posts) == 2 and all(post["fixture_credential_confirmed"] for post in posts),
            "expected exactly two authenticated native POSTs")
    gateway_posts = [post for post in posts if post["body"].get("type") == "comment"]
    cli_posts = [post for post in posts if "type" not in post["body"]]
    require(len(gateway_posts) == len(cli_posts) == 1, "expected explicit gateway comment type and omitted CLI type")
    gateway, cli = gateway_posts[0], cli_posts[0]
    require(gateway["key"] == record["expected_gateway_key"], "gateway native key differed")
    require(gateway["body"] == {"type": "comment", **cli["body"]}
            and cli["body"]["parent_id"] == ROOT, "the two POSTs must carry the same parent and content")
    if mode == "synthetic_agent_env":
        require(isinstance(cli["key"], str) and cli["key"].startswith("cli-task-v1:")
                and cli["key"] != gateway["key"], "expected a separate task-derived CLI key")
    else:
        expected_cli_key = {"default": None, "same_request_id": REQUEST}.get(mode, gateway["key"])
        require(cli["key"] == expected_cli_key, "CLI native key differed")

    if mode == "same_native_key":
        require(sorted(post["status"] for post in posts) == [200, 409],
                "strict comparison must commit one POST and reject the other")
    else:
        require(all(post["status"] == 200 for post in posts), "expected both POSTs to return a receipt")
    for post in posts:
        require(bool(post["comment_id"]) == (post["status"] == 200), "native receipt did not match HTTP status")
    require((record["cli_exit"] == 0) == (cli["status"] == 200)
            and record.get("cli_comment") == cli["comment_id"], "CLI exit or receipt did not match native response")
    expected_gateway_status = "confirmed" if gateway["status"] == 200 else "unknown"
    require(record["gateway_status"] == expected_gateway_status and record["gateway_comment"] == gateway["comment_id"],
            "gateway status or receipt did not match native response")
    comment_ids = {post["comment_id"] for post in posts if post["comment_id"] is not None}
    expected_comments = 1 if mode.startswith("same_native_key") else 2
    require(len(comment_ids) == record["comments"] == expected_comments, "unexpected number of native comments")


if __name__ == "__main__":
    if sys.platform != "darwin" or not Path(SANDBOX_EXEC).is_file():
        raise SystemExit("This optional probe requires macOS sandbox-exec.")
    cli = shutil.which("multica")
    if cli is None:
        raise SystemExit("This optional probe requires the native Multica CLI on PATH.")
    cli = str(Path(cli).resolve())
    version = subprocess.run(
        [SANDBOX_EXEC, "-p", "(version 1) (allow default) (deny network*)", cli, "--version"],
        text=True, env={"PATH": "/usr/bin:/bin"}, capture_output=True, check=True, timeout=10,
    ).stdout.strip()
    for candidate in ("default", "synthetic_agent_env", "same_request_id", "same_native_key", "same_native_key_normalized"):
        record = {"cli_version": version, **run(cli, candidate)}
        print(json.dumps(record, ensure_ascii=False), flush=True)
        verify(record)
