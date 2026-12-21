"""Offline checks for the administrative pin. No database connection."""
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from upgrade_notice import migration, pin_reviewed


class ScopeManifest(unittest.TestCase):
    def setUp(self):
        self.header = f"/note\n\nAUTHZ-SCOPE-CHECK/1 native_{uuid4().hex} {uuid4()}"
        self.row = f"17 {uuid4()} {'a'*64} other"
        self.note = self.header + "\n" + self.row

    def test_pin_is_exact_and_optional(self):
        raw = self.note.encode()
        source = Path(__file__).with_name("install.sql").read_text()
        self.assertNotIn("INSERT INTO release_guard.scope_manifest", migration(source))
        sql = migration(source, raw)
        self.assertIn(sha256(raw).hexdigest(), sql)
        self.assertLess(sql.index("INSERT INTO release_guard.scope_manifest"),
                        sql.index("unexpected change to a recorded signal"))
        self.assertTrue(sql.rstrip().endswith("COMMIT;"))

    def test_reject_ambiguous_scope_events_or_text(self):
        for bad in (self.header, self.note+"\n", self.note.replace("native_", "old_"),
                    self.note.replace("17 ", "0 "), self.note.replace("other", "approved"),
                    self.note.replace("a"*64, "A"*64), self.note.replace("17 ", "17'; "),
                    self.note+"\n"+self.row.replace("17 ", "18 "),
                    self.note+f"\n16 {uuid4()} {'a'*64} condition"):
            with self.subTest(note=bad), self.assertRaises(ValueError):
                pin_reviewed(bad.encode())


if __name__ == "__main__":
    unittest.main()
