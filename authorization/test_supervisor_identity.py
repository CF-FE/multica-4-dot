"""Local-only supervisor identity contract. No Guard writes or credentials."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import base64
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1]/"deployment/fanren-audio/qualification"))
import authority as a


class Identity(TestCase):
    def setUp(self):
        self.req=dict(mode="supervisor_identity",task=str(uuid4()),nonce="d"*64,role="writer")
        self.row={k:str(uuid4()) for k in ("workspace","project","issue","agent","runtime")}
        self.row.update(task=self.req["task"],expires=int(time.time())+45,role="writer")
        self.query=self.enterContext(patch.object(a.native,"query",return_value=self.row))
        self.allowed=self.enterContext(patch.object(a.native,"allowed",return_value=True))

    def test_shape(self):
        for bad in ({"scope":"ticket"},{"nonce":"A"*64},{"nonce":"1\n"},{"nonce":None},
                    {"role":"other"},{"task":"invalid"},{"action":"recording.claim"}):
            with self.assertRaises(ValueError):
                a.authorize(dict(self.req,**bad),"fixture")
        self.query.assert_not_called()

    def test_denied(self):
        for bad in (dict(task=str(uuid4())),dict(role="reader"),dict(expires=int(time.time())-1),
                    dict(expires=int(time.time())+120),dict(runtime="bad")):
            with patch.dict(self.row,bad):
                self.assertIsNone(a.authorize(self.req,"fixture"))
        self.allowed.return_value=False
        self.assertIsNone(a.authorize(self.req,"fixture"))
        self.query.return_value=None
        self.assertIsNone(a.authorize(self.req,"fixture"))

    def test_domain_and_signature(self):
        call=subprocess.run
        with tempfile.TemporaryDirectory() as tmp:
            key=Path(tmp)/"key.pem"
            pub=Path(tmp)/"public.pem"
            sig=Path(tmp)/"signature"
            call(["openssl","genrsa","-out",key,"2048"],capture_output=True,check=True)
            call(["openssl","rsa","-in",key,"-pubout","-out",pub],capture_output=True,check=True)
            def sign(args,**kw):
                self.assertEqual(args[-1],"/run/guard/dispatch.key")
                return call([*args[:-1],key],**kw)
            for role in ("writer","reader"):
                self.row["role"]=role
                with patch.object(a.subprocess,"run",side_effect=sign):
                    answer=a.authorize(dict(self.req,role=role),"fixture")
                self.assertEqual(set(answer),{"message","signature"})
                self.assertEqual(answer["message"].split("\n"),["multica.supervisor.identity/v1",
                    self.req["nonce"],*[self.row[k] for k in ("workspace","project","issue","agent","runtime","task")],
                    role,str(self.row["expires"])])
                sig.write_bytes(base64.b64decode(answer["signature"],validate=True))
                call(["openssl","dgst","-sha256","-verify",pub,"-signature",sig],
                     input=answer["message"].encode(),check=True,capture_output=True)
                self.assertEqual(self.query.call_args.args[0],
                    [a.p.digest(b"fixture"),self.req["task"],role,"none","none","supervisor_identity"])
