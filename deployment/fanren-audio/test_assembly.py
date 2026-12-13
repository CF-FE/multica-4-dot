"""Test the read/write boundary without native Run credentials or production ledgers."""
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

src = Path(__file__).parent / "assembly"
spec = importlib.util.spec_from_file_location("assembly", src / "assembly.py")
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.gaps = [dict(source_slot=i, reason="AWAITING_FIRST_ADOPTION") for i in ("b", "c")]
        self.index = dict(pieces=[self.item("a")], unresolved=list(self.gaps))
        self.pins = dict(original_gaps=self.gaps, source_bindings={"b": {}},
                         baseline=sha256(a.encode(self.index)).hexdigest())

    @staticmethod
    def item(key):
        return dict(source_slot=dict(id=key, turn=key, start=0))

    def test_legacy_gap_only_replayed_in_digest(self):
        self.index["unresolved"][0] = dict(self.gaps[0], reason="BELOW_90_NEEDS_REPAIR")
        a.baseline(self.index, self.pins)
        self.assertEqual(self.index["unresolved"][0]["reason"], "BELOW_90_NEEDS_REPAIR")
        self.index["pieces"][0]["voice"] = "other"
        with self.assertRaises(RuntimeError):
            a.baseline(self.index, self.pins)

    def test_other_new_adoption_preserved(self):
        idx = a.combine(self.index, {"c": self.item("c")})
        a.baseline(idx, self.pins)
        self.assertEqual(len(a.combine(idx, {"b": self.item("b")})["pieces"]), 3)
        with self.assertRaises(RuntimeError):
            a.combine(idx, {"c": self.item("c")})

    def test_held_or_competing_slot_blocks(self):
        self.index["unresolved"][0] = dict(self.gaps[0], reason="UNKNOWN")
        with self.assertRaises(RuntimeError):
            a.baseline(self.index, self.pins)
        with self.assertRaises(RuntimeError):
            a.baseline(a.combine(self.index, {"b": self.item("b")}), self.pins)

    def test_pinned_bytes_and_live_policy(self):
        path = self.root / "policy"
        path.write_text(json.dumps(dict(minimum_ratio_bps=7500, target_minimum_ratio_bps=9500,
                                        target_maximum_ratio_bps=10500)))
        old = a.current_policy(path)[1]
        path.write_text(path.read_text().replace("7500", "8000"))
        self.assertEqual(a.current_policy(path)[0]["minimum_ratio_bps"], 8000)
        with self.assertRaises(RuntimeError):
            a.checked(path, old)
        path.write_text("{}")
        with self.assertRaises(RuntimeError):
            a.current_policy(path)

    def test_measurement_is_not_approval(self):
        r = SimpleNamespace(frozen_count=len, REFERENCE={}, pace_tool=SimpleNamespace(
            measure_wav=lambda *args, **kw: dict(artifact_sha256="a", sample_rate_hz=24000,
                                               status="below_minimum")))
        with self.assertRaises(RuntimeError):
            a.measure(r, self.root, "a", "test", dict(minimum_ratio_bps=8000))

    def test_one_batch_wins(self):
        target = self.root / "published"
        def submit(key):
            stage = self.root / key
            stage.mkdir()
            (stage / "adoption.json").write_text(key)
            return a.publish(stage, target)
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(submit, ["first", "second"])), 1)
        before = (target / "adoption.json").read_bytes()
        self.assertFalse(submit("replay"))
        self.assertEqual(before, (target / "adoption.json").read_bytes())

    def test_interruption_before_rename(self):
        target = self.root / "published"
        with self.assertRaises(OSError):
            a.publish(self.root / "not-staged", target)
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
