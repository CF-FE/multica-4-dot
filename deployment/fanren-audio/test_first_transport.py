"""In-memory authority response shapes. Never connects to a service."""
import io
import json
from pathlib import Path
from types import ModuleType
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import first_release


class Responses(TestCase):
    def setUp(self):
        self.g=ModuleType("client")
        self.g.__file__=str(Path(__file__).resolve())
        exec(compile(first_release.recording_client(),"guard_writer.py","exec"),vars(self.g))
        self.enterContext(patch.object(self.g.ssl,"SSLContext"))
        self.enterContext(patch.object(Path,"read_bytes",return_value=b'{"host":"fixture","port":1234}'))
        self.conn=self.enterContext(patch.object(self.g,"HTTPSConnection")).return_value

    def feed(self,rows):
        data=self.g.canonical(dict(bindings=rows))
        r=self.conn.getresponse.return_value
        r.status=200
        r.read.side_effect=io.BytesIO(data).read
        return len(data)

    def test_seven_to_full_and_history(self):
        for n in (7,11,59,120):
            rows=[dict(id="native_"+uuid4().hex,agent=str(uuid4()),action="recording.produce",
                       executions=[str(uuid4())],candidate="d"*64,workspace=str(uuid4()),
                       issue=str(uuid4()),project=str(uuid4()),decision_id="native_"+uuid4().hex,
                       adapter="external_effect",level=2,policy="e"*64,max_uses=1,
                       purpose="episode_first_take",review_ref=dict(id=str(uuid4()),revision=1,sha="a"*64))
                  for _ in range(n)]
            size=self.feed(rows)
            if n>=59:
                self.assertGreater(size,8192)
            self.assertEqual(self.g.request("fixture",dict(mode="resolve",action="recording.produce"))["bindings"],rows)
            self.conn.close.assert_called()

    def test_oversize_and_non_discovery_never_truncate(self):
        for mode,action,size in (("resolve","recording.claim",262144),("resolve","recording.rework",262144),
                                 ("prepare","recording.claim",8192),("resolve","artifact.freeze",8192)):
            self.feed(["x"*size])
            with self.assertRaises(ConnectionError):
                self.g.request("fixture",dict(mode=mode,action=action))
