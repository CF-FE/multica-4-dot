"""One local button starts the five-minute native Multica login for Win review."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from subprocess import Popen, PIPE, STDOUT, DEVNULL
from threading import Lock, Thread, Event
from urllib.parse import parse_qs, urlsplit
from time import monotonic, sleep
import socket

HOST = "127.0.0.1"
PORT = 18479
SSH = ["ssh", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=7"]
WIN = "admin@192.168.100.35"
lock = Lock()
done = Event()
target = None


def callback(url):
    u = urlsplit(url)
    args = parse_qs(u.query)
    cb = urlsplit(args["cli_callback"][0])
    if (u.scheme, u.netloc, u.path) != ("http", "10.207.56.3:3000", "/login") or not args.get("cli_state"):
        raise ValueError("untrusted login endpoint")
    if cb.scheme != "http" or cb.hostname != HOST or cb.path != "/callback" or not 1024 <= cb.port <= 65535:
        raise ValueError("untrusted callback")
    return cb.port


def watch(login, tunnel):
    global target
    try:
        if login.wait(timeout=310) == 0:
            print("Win review login complete", flush=True)
            done.set()
        else:
            print("Login expired. Use the same local button.", flush=True)
    finally:
        tunnel.terminate()
        if login.poll() is None:
            login.terminate()
        with lock:
            target = None


def begin():
    global target
    with lock:
        if target:
            return target
        login = Popen(SSH + [WIN, "multica", "--profile", "fanren-review", "login",
                             "--callback-host", HOST], stdout=PIPE, stderr=STDOUT, text=True)
        tunnel = None
        try:
            for line in login.stdout:
                if line.strip().startswith("http://10.207.56.3:3000/login?"):
                    url = line.strip()
                    port = callback(url)
                    break
            else:
                raise ValueError("No login URL")
            tunnel = Popen(SSH + ["-N", "-o", "ExitOnForwardFailure=yes", "-L",
                                  f"{HOST}:{port}:{HOST}:{port}", WIN], stdout=DEVNULL, stderr=DEVNULL)
            for _ in range(40):
                sleep(.15)
                if tunnel.poll() is not None:
                    raise OSError("cannot forward")
                try:
                    with socket.create_connection((HOST,port), timeout=1) as sock:
                        sock.sendall(b"GET / HTTP/1.0\r\n\r\n")
                        if b"404" in sock.recv(64):
                            break
                except OSError:
                    pass
            else:
                raise OSError("callback unavailable")
            target = url
            Thread(target=watch, args=(login,tunnel), daemon=False).start()
            return target
        except Exception:
            login.terminate()
            if tunnel:
                tunnel.terminate()
            raise


class Page(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") != f"{HOST}:{PORT}":
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write('<h2>Multica · Win 审核环境</h2><form method="post"><button>使用原 cloud-work 账号登录</button></form><p>点击后五分钟内完成。若过期请返回此页重试。</p>'.encode())

    def do_POST(self):
        if (self.path != "/" or self.headers.get("Host") != f"{HOST}:{PORT}"
                or self.headers.get("Origin") != f"http://{HOST}:{PORT}"):
            return self.send_error(403)
        try:
            location = begin()
        except Exception:
            return self.send_error(503, "Check Win login connection")
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()


if __name__ == "__main__":
    with ThreadingHTTPServer((HOST, PORT), Page) as server:
        server.timeout = 1
        until = monotonic()+1800
        print(f"Ready http://{HOST}:{PORT}/", flush=True)
        while not done.is_set() and monotonic() < until:
            server.handle_request()
