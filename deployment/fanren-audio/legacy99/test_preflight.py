import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from preflight import trace, digest


class Preflight(unittest.TestCase):
    def test_path_and_copies(self):
        raw = b"raise RuntimeError('never execute')"
        pin = digest(raw).encode()
        consumer = b"pin=" + pin
        files = dict(original=raw, reader=consumer, duplicate=consumer,
                     current=digest(consumer).encode(), unrelated=b"independent")
        with patch.dict("preflight.ORIGINALS", original=pin.decode()):
            self.assertEqual(trace(files, ["current"], "original"), ["current", "duplicate", "original"])
            self.assertEqual(trace(files, ["unrelated"], "original"), [])
            files["original"] += b"!"
            with self.assertRaises(ValueError):
                trace(files, ["current"], "original")
