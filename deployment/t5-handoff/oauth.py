"""Interactive loopback OAuth with PKCE. No access to approval credentials."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import subprocess
import time
from threading import Lock
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

SERVICES = ("multica-backend", "mailbox")
CALLBACK = "http://127.0.0.1:18472/callback"
VAULT = Path("/var/lib/t5-oauth")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("unexpected redirect")


def origin(service):
    if service not in SERVICES:
        raise ValueError("unknown service")
    return "https://mcp.aojiang.online/" + service


def post(service, path, params):
    registering = path == "/register"
    data = json.dumps(params).encode() if registering else urlencode(params).encode()
    req = Request(origin(service) + path, data=data, headers={
        "Content-Type": "application/json" if registering else "application/x-www-form-urlencoded"})
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=25) as response:
        return json.loads(response.read(65536))


def crypt(action, service, contents):
    return subprocess.run(["systemd-creds", action, "--name=t5-" + service, "-", "-"],
                          input=contents, capture_output=True, check=True, timeout=10).stdout


def save(service, client, response, previous=None):
    if response["token_type"].lower() != "bearer" or not response["access_token"]:
        raise ValueError("invalid response")
    record = dict(client=client, access=response["access_token"],
                  refresh=response.get("refresh_token") or previous,
                  expiry=time.time() + int(response["expires_in"]))
    if not record["refresh"]:
        raise ValueError("no refresh grant")
    blob = crypt("encrypt", service, json.dumps(record).encode())
    temp = VAULT / (service + ".new")
    with temp.open("wb") as handle:
        handle.write(blob)
        handle.flush()
        os.fsync(handle.fileno())
    temp.replace(VAULT / service)
    return record["access"]


def access(service):
    base = origin(service)
    record = json.loads(crypt("decrypt", service, (VAULT / service).read_bytes()))
    if record["expiry"] > time.time() + 180:
        return record["access"]
    result = post(service, "/token", dict(grant_type="refresh_token", client_id=record["client"],
                  refresh_token=record["refresh"], resource=base + "/mcp"))
    return save(service, record["client"], result, record["refresh"])


class LoginServer(ThreadingHTTPServer):
    daemon_threads = False
    request_queue_size = 32

    def __init__(self):
        self.guard = Lock()
        self.remaining = [s for s in SERVICES if not (VAULT / s).exists()]
        self.pending = None
        self.clients = {}
        super().__init__(("127.0.0.1", 18472), Login)


class Login(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def reply(self, code, message, redirect=None):
        self.send_response(code)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        if redirect:
            self.send_header("Location", redirect)
        self.end_headers()
        self.wfile.write(message.encode())

    def do_GET(self):
        if self.headers.get("Host") != "127.0.0.1:18472":
            return self.reply(403, "Invalid host")
        path = urlsplit(self.path)
        if path.path not in ("/start", "/callback"):
            return self.reply(404, "Not found")
        with self.server.guard:
            if not self.server.remaining:
                return self.reply(200, "授权已完成")
            self.handle_login(path)

    def handle_login(self, path):
        try:
            if path.path == "/start":
                return self.begin(self.server.remaining[0])
            if path.path != "/callback":
                return self.reply(404, "Not found")
            query = parse_qs(path.query)
            task = self.server.pending
            if not task or query.get("state") != [task["state"]] or len(query.get("code", [])) != 1:
                return self.reply(400, "授权未完成。请从本机入口重试。")
            service = task["service"]
            if query.get("iss", [origin(service)]) != [origin(service)]:
                return self.reply(403, "Issuer mismatch")
            self.server.pending = None
            token = post(service, "/token", dict(grant_type="authorization_code", code=query["code"][0],
                         client_id=task["client"], code_verifier=task["verifier"], redirect_uri=CALLBACK,
                         resource=origin(service) + "/mcp"))
            save(service, task["client"], token)
            self.server.remaining.pop(0)
            print(service, "grant stored", flush=True)
            if self.server.remaining:
                return self.reply(303, "", "/start")
            self.reply(200, "两个服务已完成授权，可以关闭本页。等待 Worker 核对身份。")
        except Exception as exc:
            print("login failed", type(exc).__name__, flush=True)
            self.reply(502, "授权未完成，请返回本机 /start 重试。")

    def begin(self, service):
        pending = self.server.pending
        if pending and time.monotonic() - pending["started"] < 600:
            return self.reply(302, "", pending["url"])
        client = self.server.clients.get(service)
        if not client:
            client = post(service, "/register", dict(client_name="T5 Worker", redirect_uris=[CALLBACK],
                          grant_types=["authorization_code", "refresh_token"], response_types=["code"],
                          token_endpoint_auth_method="none", scope="read:user"))["client_id"]
            self.server.clients[service] = client
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        state = secrets.token_urlsafe(32)
        params = dict(response_type="code", client_id=client, redirect_uri=CALLBACK, state=state,
                      scope="read:user", resource=origin(service) + "/mcp", code_challenge=challenge,
                      code_challenge_method="S256")
        url = origin(service) + "/authorize?" + urlencode(params)
        self.server.pending = dict(state=state, verifier=verifier, client=client, service=service,
                                   started=time.monotonic(), url=url)
        self.reply(302, "", url)


if __name__ == "__main__":
    os.umask(0o077)
    with LoginServer() as server:
        server.timeout = 2
        end = time.monotonic() + 1800
        while server.remaining and time.monotonic() < end:
            server.handle_request()
