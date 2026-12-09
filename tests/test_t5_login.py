import importlib.util
from pathlib import Path
import socket
import threading
import unittest
from unittest.mock import patch
from http.client import HTTPConnection

spec = importlib.util.spec_from_file_location("login", Path(__file__).resolve().parents[1] / "deployment/t5-handoff/oauth.py")
login = importlib.util.module_from_spec(spec)
spec.loader.exec_module(login)


class LoginTests(unittest.TestCase):
    def test_idle_and_double_open(self):
        with patch.object(login, "VAULT", Path("/nonexistent")), patch.object(login, "post", return_value={"client_id": "id"}) as register:
            with patch.object(login.LoginServer, "server_bind", lambda self: self.socket.bind(("127.0.0.1", 0))):
                server = self.enterContext(login.LoginServer())
            addr = server.socket.getsockname()
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(server.shutdown)
            self.enterContext(socket.create_connection(addr))
            def get(path):
                c = HTTPConnection(*addr, timeout=1)
                c.request("GET", path, headers={"Host": "127.0.0.1:18472"})
                r = c.getresponse()
                r.read()
                c.close()
                return r.status, r.getheader("Location")
            self.assertEqual(get("/")[0], 404)
            first = get("/start")
            self.assertEqual(first[0], 302)
            self.assertEqual(get("/callback?code=x&state=wrong")[0], 400)
            self.assertEqual(first, get("/start"))
            register.assert_called_once()
