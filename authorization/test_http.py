"""Real Guard HTTPS loopback, disposable credentials and native authorization fixtures."""
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_native_sources as fixture
import test_native_business as business
import test_reply_stop
import test_cross_native

client = fixture.cli.client
guard = fixture.guard
wire = client.request


class Transport:
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        cert, key = root / "cert.pem", root / "key.pem"
        subprocess.run(["openssl", "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                        "-nodes", "-x509", "-days", "1", "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(key), "-out", str(cert)],
                       check=True, capture_output=True)
        server = guard.Server(("127.0.0.1", 0), guard.Handler)
        cls.addClassCleanup(server.server_close)
        server.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server.context.load_cert_chain(cert, key)
        (root / "endpoint.json").write_text(json.dumps(dict(host="127.0.0.1", port=server.server_port)))
        override = patch.object(client, "ROOT", root)
        override.start()
        cls.addClassCleanup(override.stop)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)

    def call(self, request):
        try:
            return wire(self.token, request)
        except PermissionError:
            return None


class Dispatch(Transport, unittest.TestCase):
    def test_scope_free(self):
        task, answer = str(uuid4()), str(uuid4())
        req = dict(mode="reply_intent", task=task, answer_id=answer, kind="feedback")
        token = "mat_" + "b"*40
        with patch.object(guard,"authorize",return_value={"intent":"feedback"}) as handler:
            with self.assertRaises(PermissionError):
                wire("invalid", req)
            for payload in (dict(req,scope="bad"), dict(req,kind="unknown"), dict(req,answer_id="bad"),
                            dict(req,mode="invalid"), dict(mode="resolve",task=task,action="issue.read",role="admin")):
                with self.assertRaises(ConnectionError):
                    wire(token,payload)
            handler.assert_not_called()
            self.assertEqual(wire(token,req),{"intent":"feedback"})
            handler.assert_called_once_with(req,token)


@unittest.skipUnless(os.getenv("GUARD_SYNTHETIC")=="1","disposable DB required")
class Native(Transport, fixture.Enrollment):
    pass


@unittest.skipUnless(os.getenv("GUARD_SYNTHETIC")=="1","disposable DB required")
class Downstream(Transport, business.Business):
    pass


class CrossHTTP(Transport,test_cross_native.Cross):
    pass

class StopHTTP(Transport, test_reply_stop.Stop):
    pass

if __name__ == "__main__":
    unittest.main()
