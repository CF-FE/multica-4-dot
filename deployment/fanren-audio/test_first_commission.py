"""Local temporary roots only. No native authority or production reads."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

import first_commission as c
import first_workspace as ws


class Commission(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(ws,"ROOT",self.root))
        self.enterContext(patch.dict(ws.TRUSTED,clear=True))
        self.enterContext(patch.object(c,"_operator"))
        self.acl=self.enterContext(patch.object(ws,"_secure"))
        self.clock=self.enterContext(patch.object(c,"datetime",wraps=__import__("datetime").datetime))
        self.clock.now.return_value=self.clock.fromisoformat("2026-12-21T00:00:00Z")
        self.doc=c.envelope(*(str(uuid4()) for _ in range(3)),"a"*64)
        self.scope=self.doc["scope"]
        self.folder=self.root/self.scope["directory"]
        self.raw=c.canonical(self.doc)
        self.enterContext(patch.object(c,"PIN",c.digest(self.raw)))

    def test_real_schema_history_gate_and_no_recreation(self):
        result=c.commission(self.raw)
        self.assertFalse(result["execution_permitted"])
        self.assertEqual(ws.TRUSTED,{})
        spec=dict(self.scope,enabled=True,issue_number=179,reviewer=self.doc["reviewer"],
                  limits=self.doc["limits"],valid_until=self.doc["valid_until"])
        ws.TRUSTED[spec["issue_id"]]=result["workspace_sha256"]
        self.assertEqual(ws.root(spec,history=True),self.root)
        with self.assertRaisesRegex(ValueError,"paused"):
            ws.root(spec)
        ws.TRUSTED.clear()
        (self.folder/"first-quota.sqlite3").unlink()
        with self.assertRaises(ValueError):
            c.commission(self.raw)
        self.folder.rename(self.root/"lost")
        with self.assertRaises(FileExistsError):
            c.commission(self.raw)
        self.assertFalse(self.folder.exists())

    def test_tampered_even_if_repinned(self):
        for change in (dict(scope=dict(self.scope,writer=str(uuid4()))),
                       dict(scope=dict(self.scope,freeze=dict(file="freeze.json",sha256="a"*64))),
                       dict(heart=True),dict(limits={}),dict(pending=True),dict(prior_uses=False),
                       dict(execution_permitted=True),dict(history_continuous=False)):
            raw=c.canonical(dict(self.doc,**change))
            with patch.object(c,"PIN",c.digest(raw)), self.assertRaises(ValueError):
                c.commission(raw)
        self.assertEqual(list(self.root.iterdir()),[])

    def test_no_authority_or_expired(self):
        with patch.object(c,"PIN",None),self.assertRaises(ValueError):
            c.commission(self.raw)
        self.clock.now.return_value=self.clock.fromisoformat(self.doc["valid_until"])
        with self.assertRaises(ValueError):
            c.commission(self.raw)
        self.assertEqual(list(self.root.iterdir()),[])

    def test_existing_folder_and_acl(self):
        self.acl.side_effect=PermissionError
        with self.assertRaises(PermissionError):
            c.commission(self.raw)
        self.assertEqual(list(self.root.iterdir()),[])
        self.folder.mkdir()
        with self.assertRaises(ValueError):
            c.commission(self.raw)
        self.assertEqual(list(self.folder.iterdir()),[])

    def test_interruption_preserves_marker(self):
        with patch.object(c.first_quota,"_schema",side_effect=OSError),self.assertRaises(OSError):
            c.commission(self.raw)
        self.assertTrue((self.folder/"stop-new").exists())
        with self.assertRaises(ValueError):
            c.commission(self.raw)
