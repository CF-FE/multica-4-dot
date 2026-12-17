from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import HISTORY, BASE, closure, digest, verify_history


class Audit(unittest.TestCase):
    def test_closure_and_tamper(self):
        files = {"root": b"frozen", "direct": digest(b"frozen").encode(), "other": b"else"}
        files["reader"] = digest(files["direct"]).encode()
        pins = {"root": digest(files["root"])}
        self.assertEqual(closure(files, pins), (["direct"], ["direct", "reader", "root"]))
        files["root"] += b"!"
        with self.assertRaises(ValueError):
            closure(files, pins)

    def test_passive_receipt_reference(self):
        name, sha = HISTORY["024-026-dylan-r2"]
        originals = {sha: BASE + name}
        run = "99999999-9999-4999-8999-999999999999"
        row = dict(adapter_sha256=sha, casting_adapter_sha256=HISTORY["casting-proposals-r2"][1],
                   run_id=run, api_action=run + "/09-04/r2/024-026-dylan-r2/T024/1")
        def verify(**changes):
            return verify_history(dict(row, **changes), "024-026-dylan-r2", "T024", originals)
        self.assertEqual(verify(), BASE + name)
        for key in ("adapter_sha256", "casting_adapter_sha256", "api_action", "run_id"):
            with self.assertRaises(ValueError):
                verify(**{key: "wrong"})
