"""Reuse original MCP connections for one sweep, with independent project sessions."""

from concurrent.futures import Future
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import subprocess
from threading import Lock, RLock, Thread, get_ident
import time

from oauth import access, origin

TOOLS = {"mailbox": {"whoami", "list_events", "get_job", "get_result", "publish_result"},
         "multica-backend": {"get_t5_binding", "list_instances", "get_project", "get_issue", "read_issue_thread",
                              "list_issue_runs", "get_run", "reply_issue_thread"}}
WRITES = {"publish_result", "reply_issue_thread"}
HISTORICAL_JOBS = {"t5-clou157-20261209-01", "t5-clou158-20261209-01"}
TOKEN_LOCK = {service: Lock() for service in TOOLS}
TIMING_LOCK = Lock()
PYTHON = "/opt/decision-service/current/.venv/bin/python"
CONTROL = Path("/etc/t5-handoff/projects.json")
MAX_FRAME = 8 * 1024 * 1024
READ_TIMEOUT = {"mailbox": 60, "multica-backend": 25}
PUBLISH_TIMEOUT = 115

CLIENT = """
import asyncio, json, sys, time
from contextlib import AsyncExitStack
from decision_service.dot_poll import mcp_connection

def emit(command, **result):
    print(json.dumps(dict(id=command["id"], **result), ensure_ascii=False), flush=True)

async def serve(queue, first):
    started = time.monotonic()
    initialize_ms = None
    command = first
    initialized = False
    try:
        settings = first["connect"]
        async with AsyncExitStack() as stack:
            async with asyncio.timeout(settings["initialize_timeout"]):
                call = await stack.enter_async_context(
                    mcp_connection(settings["url"], settings["token"], settings["timeout"]))
            initialize_ms = round((time.monotonic()-started)*1000)
            initialized = True
            while command is not None:
                started = time.monotonic()
                try:
                    async with asyncio.timeout(command["timeout"]):
                        result = await call(command["tool"], command["args"])
                except Exception:
                    emit(command, initialize_ms=initialize_ms,
                         tool_ms=round((time.monotonic()-started)*1000), ok=False)
                    command = None
                    return
                emit(command, initialize_ms=initialize_ms,
                     tool_ms=round((time.monotonic()-started)*1000), ok=True, result=result)
                initialize_ms = None
                command = None
                command = await queue.get()
    except (Exception, asyncio.CancelledError):
        if command is not None:
            elapsed = round((time.monotonic()-started)*1000)
            emit(command, initialize_ms=initialize_ms if initialized else elapsed,
                 tool_ms=elapsed if initialized else None, ok=False)

async def main():
    channels = {}
    tasks = set()
    try:
        while wire := await asyncio.to_thread(sys.stdin.buffer.readline, 8 * 1024 * 1024 + 1):
            if len(wire) > 8 * 1024 * 1024:
                raise ValueError("oversized local frame")
            command = json.loads(wire)
            scope = command["scope"]
            if command.get("close"):
                for key in [key for key in channels if key[0] == scope]:
                    queue, _ = channels.pop(key)
                    queue.put_nowait(None)
                continue
            key = scope, command["service"]
            existing = channels.get(key)
            if existing is None:
                queue = asyncio.Queue()
                task = asyncio.create_task(serve(queue, command))
                channels[key] = queue, task
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            else:
                queue, task = existing
                if task.done():
                    emit(command, initialize_ms=None, tool_ms=0, ok=False)
                else:
                    queue.put_nowait(command)
    finally:
        for queue, _ in channels.values():
            queue.put_nowait(None)
        await asyncio.gather(*tasks, return_exceptions=True)

asyncio.run(main())
"""


def _now():
    return time.monotonic()


def _timing(service, tool, job, phase, elapsed, outcome):
    if elapsed is not None:
        with TIMING_LOCK:
            print(json.dumps(dict(event="t5_mcp_timing", service=service, tool=tool, phase=phase,
                                  elapsed_ms=elapsed, outcome=outcome,
                                  job_sha256=sha256(job.encode()).hexdigest() if job else None)), flush=True)


class _Broker:
    """One interpreter with a multiplexed pipe. Never retry a request on failure."""

    def __init__(self):
        self.process = subprocess.Popen([PYTHON, "-IB", "-c", CLIENT], env={}, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        os.set_blocking(self.process.stdin.fileno(), False)
        self.guard = Lock()
        self.writing = Lock()
        self.pending = {}
        self.sequence = 0
        self.finished = False
        self.reader = Thread(target=self._receive, name="t5-mcp-receive", daemon=True)
        self.reader.start()

    def _receive(self):
        try:
            # Buffer reads while preserving one JSON frame per line.
            with os.fdopen(os.dup(self.process.stdout.fileno()), "rb") as output:
                while wire := output.readline(MAX_FRAME + 1):
                    if len(wire) > MAX_FRAME:
                        raise ValueError("oversized local frame")
                    response = json.loads(wire)
                    with self.guard:
                        future = self.pending.pop(response["id"], None)
                    if future is not None:
                        future.set_result(response)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        finally:
            with self.guard:
                self.finished = True
                for future in self.pending.values():
                    future.set_exception(RuntimeError("MCP connection unavailable"))
                self.pending.clear()

    def _send(self, message, deadline):
        frame = memoryview(json.dumps(message, ensure_ascii=False, allow_nan=False).encode() + b"\n")
        if len(frame) > MAX_FRAME:
            raise ValueError("oversized local frame")
        with self.writing:
            fd = self.process.stdin.fileno()
            while frame:
                remaining = deadline - _now()
                if remaining <= 0 or not select.select([], [fd], [], remaining)[1]:
                    # A partial message must never be followed by another request.
                    self.process.stdin.close()
                    raise TimeoutError("MCP process input unavailable")
                try:
                    frame = frame[os.write(fd, frame):]
                except BlockingIOError:
                    continue

    def call(self, message, timeout):
        deadline = _now() + timeout
        future = Future()
        with self.guard:
            if self.finished:
                raise RuntimeError("MCP connection unavailable")
            self.sequence += 1
            request_id = self.sequence
            self.pending[request_id] = future
        try:
            self._send(dict(message, id=request_id), deadline)
            return future.result(timeout=max(0, deadline - _now()))
        finally:
            with self.guard:
                self.pending.pop(request_id, None)

    def discard(self, scope):
        try:
            self._send(dict(scope=scope, close=True), _now() + 1)
        except (OSError, ValueError):
            pass

    def close(self):
        with self.writing:
            self.process.stdin.close()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.reader.join(timeout=1)
        self.process.stdout.close()


class _Lane:
    """One project scope, with a separate MCP session and identity per service."""

    def __init__(self, broker, number, source):
        self.broker, self.number, self.source = broker, number, source
        self.guard = RLock()
        self.started = set()
        self.identities = {}
        self.failed = False

    def _call(self, service, tool, args, job):
        if self.failed:
            raise RuntimeError("MCP project unavailable")
        cold = service not in self.started
        timeout = PUBLISH_TIMEOUT if tool == "publish_result" else READ_TIMEOUT[service]
        command = dict(scope=self.number, service=service, tool=tool, args=args, timeout=timeout)
        started = _now()
        try:
            if cold:
                with TOKEN_LOCK[service]:
                    token = access(service)
                command["connect"] = dict(url=origin(service) + "/mcp", token=token,
                                          timeout=max(READ_TIMEOUT[service], PUBLISH_TIMEOUT)
                                          if service == "mailbox" else READ_TIMEOUT[service],
                                          initialize_timeout=READ_TIMEOUT[service])
            response = self.broker.call(command, timeout + 5 + (READ_TIMEOUT[service] if cold else 0))
        except Exception:
            self.failed = True
            _timing(service, tool, job, "transport" if cold else "call",
                    round((_now()-started)*1000), "unconfirmed")
            raise
        initialized = response.get("initialize_ms")
        elapsed = response.get("tool_ms")
        _timing(service, tool, job, "initialize", initialized, "ok" if elapsed is not None else "unavailable")
        _timing(service, tool, job, "call", elapsed, "ok" if response.get("ok") else "unconfirmed")
        if response.get("ok") is not True or not isinstance(response.get("result"), dict):
            self.failed = True
            raise RuntimeError("MCP response unconfirmed")
        self.started.add(service)
        return response["result"]

    def identity(self, service, job=None):
        with self.guard:
            if self.failed:
                raise RuntimeError("MCP project unavailable")
            if service not in self.identities:
                tool = "whoami" if service == "mailbox" else "list_instances"
                data = self._call(service, tool, {}, job)
                valid = ((data.get("service"), data.get("subject")) == ("task-mailbox", self.source.mailbox_subject)
                         if service == "mailbox" else data.get("instances") == [
                             {"instance_id": "tencent", "workspace_ids": [self.source.workspace]}])
                if not valid:
                    self.failed = True
                    raise ValueError("identity changed")
                self.identities[service] = data
            return self.identities[service]

    def call(self, service, tool, args, job=None):
        with self.guard:
            identity = self.identity(service, job)
            if (service, tool) in {("mailbox", "whoami"), ("multica-backend", "list_instances")}:
                return deepcopy(identity)
            return self._call(service, tool, args, job)

    def close(self):
        with self.guard:
            self.failed = True
            self.broker.discard(self.number)


class Transport:
    """The sweep owns this context, including the main thread inbox connection."""

    def __init__(self, source, registry=None):
        self.registry = registry
        self.source = source
        self.guard = Lock()
        self.broker = None
        self.lanes = {}
        self.next_lane = 0
        self.jobs = {}

    def __enter__(self):
        if self.broker is not None:
            raise RuntimeError("MCP sweep already open")
        self.broker = _Broker()
        return self

    def __exit__(self, *_):
        self.broker.close()
        self.broker = None
        self.lanes.clear()
        self.jobs.clear()

    def _lane(self, key, *, replace_failed=False):
        retired = None
        with self.guard:
            if self.broker is None:
                raise RuntimeError("MCP sweep must be opened")
            if replace_failed and key in self.lanes and self.lanes[key].failed:
                retired = self.lanes.pop(key)
            if key not in self.lanes:
                self.next_lane += 1
                self.lanes[key] = _Lane(self.broker, self.next_lane, self.source)
            lane = self.lanes[key]
        if retired is not None:
            retired.close()
        return lane

    def _release(self, key):
        with self.guard:
            temporary = self.lanes.pop(key, None)
        if temporary is not None:
            temporary.close()

    def _adopt(self, temporary, project):
        retired = None
        with self.guard:
            lane = self.lanes.pop(temporary)
            existing = self.lanes.setdefault(project, lane)
            writable = not existing.failed
            if not writable:
                key = ("reconcile", *project[1:])
                if key in self.lanes and self.lanes[key].failed:
                    retired = self.lanes.pop(key)
                existing = self.lanes.setdefault(key, lane)
        if retired is not None:
            retired.close()
        if existing is not lane:
            lane.close()
        return existing, writable

    def mail(self, operation, value, *, project_hint=None):
        if operation == "events":
            return self._lane(("inbox",)).call(
                "mailbox", "list_events", {"recipient": "cloud-dot", "cursor": int(value), "limit": 50})
        if operation != "job":
            raise ValueError("unsupported read")
        with self.guard:
            self.jobs.pop(value, None)
        key = ("project", project_hint) if project_hint else ("job", value)
        lane = self._lane(key)
        writable = not lane.failed
        if not writable and project_hint:
            lane = self._lane(("reconcile", project_hint), replace_failed=True)
        try:
            job = lane.call("mailbox", "get_job", {"job_id": value}, value)
            version = job["latest_result_version"]
            target = job["payload"]["target"]
            project = target["project_id"]
            if (job["job_id"] != value or job["payload"]["recipient"] != "cloud-dot"
                    or type(version) is not int or not 0 <= version <= 1
                    or not isinstance(project, str) or not project
                    or (project_hint and project != project_hint)):
                raise ValueError("job requires reconciliation")
            if not project_hint:
                lane, writable = self._adopt(key, ("project", project))
            results = [lane.call("mailbox", "get_result", {"job_id": value, "version": 1}, value)] if version else []
        except Exception:
            if not project_hint:
                self._release(key)
            raise
        with self.guard:
            self.jobs[value] = (get_ident(), project, writable)
        return {"job": job, "results": results}

    def for_job(self, source, job, policy):
        owner = get_ident()
        with self.guard:
            checked = self.jobs.get(job)
        if (checked != (owner, source.project, True) or source.workspace != policy["workspace_id"]
                or source.workspace != self.source.workspace or source.mailbox_subject != self.source.mailbox_subject):
            raise ValueError("writer policy mismatch")
        lane = self._lane(("project", source.project))
        if (lane.identity("mailbox", job).get("t5_routing") is not True
                or lane.identity("multica-backend", job).get("t5_writer") is not True):
            raise ValueError("writer policy mismatch")
        selected = deepcopy(policy)

        def call(service, tool, args):
            if tool not in TOOLS[service]:
                raise ValueError("unsupported route")
            if get_ident() != owner:
                raise ValueError("job changed thread")
            if tool in {"get_job", "get_result", "publish_result", "get_t5_binding"} and args["job_id"] != job:
                raise ValueError("job changed")
            if tool == "get_t5_binding" and "delegation_id" in selected:
                self.registry.admit(source.project, job, selected, tool)
            if tool in WRITES:
                if self.broker is None or job in HISTORICAL_JOBS:
                    raise ValueError("writes disabled")
                with self.guard:
                    if self.jobs.get(job) != checked:
                        raise ValueError("job changed")
                current = (self.registry.admit(source.project, job, selected, tool) if self.registry is not None else
                           json.loads(CONTROL.read_bytes())["projects"][source.project])
                if current != selected or (
                        current["mode"] != "managed" and not (current["mode"] == "drain" and tool == "publish_result")):
                    raise ValueError("cutover changed")
                if tool == "reply_issue_thread" and (args["project_id"], args["workspace_id"]) != (
                        source.project, source.workspace):
                    raise ValueError("project changed")
            return lane.call(service, tool, args, job)

        return call
