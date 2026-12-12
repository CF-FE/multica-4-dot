import unittest
from project_probe import inspect


class Probe(unittest.TestCase):
    def setUp(self):
        self.rows = {name: dict(id=name, workspace_id="w", lead_type="agent", lead_id="lead", archived_at=None)
                     for name in ("a", "b", "lead")}

    def read(self, kind, identifier):
        self.assertEqual(kind, "agent" if identifier == "lead" else "project")
        return self.rows[identifier]

    def test_shared_lead(self):
        self.assertEqual(inspect("w", ["a", "b"], self.read)["synthetic_foreign_rejected"], 2)

    def test_incomplete_or_foreign(self):
        with self.assertRaises(ValueError):
            inspect("w", ["a", "a"], self.read)
        for kind in ("b", "lead"):
            for field in ("archived_at", "id", "workspace_id"):
                with self.subTest(kind=kind, field=field), self.assertRaises(ValueError):
                    inspect("w", ["a", "b"], lambda _, k: dict(self.rows[k], **({field:"x"} if k==kind else {})))
