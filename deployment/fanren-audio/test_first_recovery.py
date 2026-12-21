import unittest

import first_recovery
import test_first_access as fixture


class Recovery(unittest.TestCase):
    put = fixture.Access.put
    slot = fixture.Access.slot
    read = fixture.Access.read
    index_fixture = fixture.Access.index_fixture
    rebind = fixture.Access.rebind

    def setUp(self):
        fixture.Access.setUp(self)
        self.data = dict(scope=self.common, purpose="internal_episode", role="C1",
                         valid_until="2099-01-01T00:00:00+00:00",
                         original=self.contract["original"], reference=self.contract["reference"],
                         **{k:self.approved[k] for k in ("text_sha", "seed", "frames", "sampling")})
        self.export["valid_until"] = self.data["valid_until"]

    def check(self, doc=None):
        if doc is not None:
            self.data.update(library_reader=self.spec["library_reader"], library=self.put("export.json", doc))
        request = self.put("request.json", self.data)
        return first_recovery.compare(self.inputs, request["file"], request["sha256"])

    def test_no_legacy_numbers_or_implicit_absence(self):
        result = self.check()
        self.assertEqual(result["next_step"], "lookup_required")
        self.assertNotIn("approval_id", result)
        self.assertNotIn(self.text, str(result))
        self.assertFalse(result["write_permitted"] or result["execution_permitted"])
        with self.assertRaises(ValueError):
            first_recovery.compare(self.inputs, "request.json", "0"*64)

    def test_reuse_and_conflicts(self):
        self.assertEqual(self.check(self.export)["next_step"], "reuse_review")
        for change in (dict(scope={}), dict(references={}), dict(active=False), dict(reader=fixture.uid(4)),
                       dict(purpose="audition"), dict(valid_until="2000-01-01T00:00:00Z")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check(dict(self.export, **change))
        self.export["references"]["C1"]["wav_sha"] = "0"*64
        with self.assertRaises(ValueError):
            self.check(self.export)

    def test_wrong_original_or_expired(self):
        for key, bad in (("text_sha", "f"*64), ("role", "C2"), ("valid_until", "2001-01-01T00:00:00Z")):
            old = self.data[key]
            self.data[key] = bad
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.check()
            self.data[key] = old
        self.put(self.data["reference"]["file"], self.wav[:-1]+b"x")
        with self.assertRaises(ValueError):
            self.check()
