"""Disposable fixtures only, no host or production writes."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import first_intake as fi
from first_episode import canonical, digest, load


class Intake(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        spec=fi.baseline()
        spec["valid_until"]="2099-01-01T00:00:00Z"
        self.enterContext(patch.object(fi,"baseline",return_value=spec))
        self.inbox=self.root/("first-inbox-"+spec["issue_id"]+"-"+spec["version"])
        self.batch=dict(entries={str(n):dict(registry_id=str(n),approval_id=str(n+1))
                                 for n in range(11)},execution_permitted=False,
                        input_approval=dict(sha256=fi.APPROVAL))
        self.sums={str(n):digest(str(n).encode()) for n in range(11)}
        keys=sorted(digest(canonical([str(n),str(n),str(n+1)])) for n in range(11))
        self.enterContext(patch.object(fi,"ROLE_KEYS",digest(canonical(keys))))
        self.enterContext(patch.object(fi,"BATCH",digest(canonical(self.batch))))
        self.raw=fi.manifest(self.batch,self.sums)
        self.pin=digest(self.raw)
        self.enterContext(patch.object(fi,"RECEIPT_SHA256",self.pin))

    def receive(self,pin,raw=None):
        with patch.object(fi,"host_acl"):
            return fi.intake(self.root,pin,raw)

    def test_acl(self):
        sid="S-1-5-21-123-456-789-1001"
        ace=dict(sid=sid,kind="Allow",mask=0x1f01ff)
        doc=dict(sid=sid,owner=sid,rules=[ace])
        fi.check_acl(doc)
        owned=dict(doc,owner="S-1-5-32-544",rules=[ace|dict(sid="S-1-3-4")])
        fi.check_acl(owned)
        with self.assertRaises(ValueError):
            fi.check_acl(dict(owned,owner="S-1-5-21-4-5-6-7"))
        for change in (dict(owner="external"),dict(rules=[]),
                       dict(rules=[ace|dict(sid="S-1-1-0")]),dict(rules=[ace|dict(kind="unknown")])):
            with self.assertRaises(ValueError):
                fi.check_acl(doc|change)
        with patch.object(fi,"host_acl",side_effect=ValueError()),self.assertRaises(ValueError):
            fi.intake(self.root,self.pin,self.raw)
        with self.assertRaises(ValueError):
            fi.intake(self.root,self.pin,self.raw,revision="wrong")
        self.assertFalse(self.inbox.exists())

    def test_external_pin(self):
        with patch.object(fi,"RECEIPT_SHA256",None),self.assertRaises(ValueError):
            self.receive(self.pin,self.raw)
        swapped=self.sums|{"1":self.sums["2"],"2":self.sums["1"]}
        raw=fi.manifest(self.batch,swapped)
        with self.assertRaises(ValueError):
            self.receive(digest(raw),raw)
        for v in ("0"*64,self.sums["2"]):
            with self.assertRaises(ValueError):
                fi.manifest(self.batch,self.sums|{"1":v})
        self.assertFalse(self.inbox.exists())

    def test_versions_verify_without_replaying_write(self):
        proof=self.receive(self.pin,self.raw)
        self.assertFalse(proof["execution_permitted"])
        self.assertEqual(proof,self.receive(self.pin))
        with self.assertRaises(FileExistsError):
            self.receive(self.pin,self.raw)
        other=fi.manifest(self.batch,self.sums|{"1":"1"*64})
        with patch.object(fi,"RECEIPT_SHA256",digest(other)),self.assertRaises(FileExistsError):
            self.receive(digest(other),other)
        self.assertEqual(proof,self.receive(self.pin))

    def test_wrong_pin_fields_or_roles_never_write(self):
        doc=load(self.raw)
        swapped=dict(doc["entries"])
        swapped["1"*64]=swapped.pop(next(iter(swapped)))
        for update in (dict(active=True),dict(execution_permitted=0),dict(text="private"),
                       dict(entries=swapped),dict(freeze_comment="other"),dict(scope={}),
                       dict(approval_sha256="0"*64),dict(turns=59)):
            raw=canonical(doc|update)
            with patch.object(fi,"RECEIPT_SHA256",digest(raw)),self.assertRaises(ValueError):
                self.receive(digest(raw),raw)
        with self.assertRaises(ValueError):
            self.receive("1"*64,self.raw)
        with self.assertRaises(ValueError):
            fi.manifest(self.batch, self.sums|{"1":"secret"})
        self.assertFalse(self.inbox.exists())

    def test_partial_and_hardlink_hold(self):
        self.receive(self.pin,self.raw)
        f=self.inbox/fi.REVISION/"manifest.json"
        os.link(f,self.root/"other")
        with self.assertRaises(ValueError):
            self.receive(self.pin)
        (self.root/"other").unlink()
        f.write_bytes(self.raw[:40])
        with self.assertRaises(ValueError):
            self.receive(self.pin)
        with self.assertRaises(FileExistsError):
            self.receive(self.pin,self.raw)
        self.assertEqual(f.read_bytes(),self.raw[:40])

    @unittest.skipUnless(os.name=="posix","POSIX symlink fixture")
    def test_redirect(self):
        other=self.root/"outside"
        other.mkdir()
        self.inbox.symlink_to(other,target_is_directory=True)
        with self.assertRaises(ValueError):
            self.receive(self.pin,self.raw)
        self.assertEqual(list(other.iterdir()),[])

    def test_verify_missing_and_expiry(self):
        with self.assertRaises(FileNotFoundError):
            self.receive(self.pin)
        fi.baseline()["valid_until"]="2000-01-01T00:00:00Z"
        with self.assertRaises(ValueError):
            self.receive(self.pin,self.raw)
        self.assertFalse(self.inbox.exists())
