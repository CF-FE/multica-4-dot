"""Exercise the shared policy and lineage invariants without production I/O."""
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from production_cycle.history import scan_history


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.scope = ("project", "cover", "chapter")
        self.policy = b'{"preview_width": 160, "required_checks": ["legible", "uncropped"]}'
        self.read_policy = Mock(return_value=self.policy)
        self.select = Mock(return_value=self.scope)
        self.standard = Mock(side_effect=lambda _reg: ({"render_width": 160}, ("first-read", "PNG")))
        cover_reviews = {
            "r3": {"legible": False, "uncropped": True},
            "r2": {"legible": True, "uncropped": True},
        }

        def evaluate(reg, standard, policy):
            criteria = json.loads(policy)
            self.assertEqual(standard["render_width"], criteria["preview_width"])
            checks = cover_reviews[reg]
            return all(checks[key] for key in criteria["required_checks"]), dict(png=reg, **checks)

        self.evaluate = Mock(side_effect=evaluate)
        self.predecessor = Mock(side_effect={"r3": "r2", "r2": "r1", "r1": None}.get)
        self.successor = Mock(side_effect={"r2": "r3", "r1": "r2"}.get)

    def scan(self):
        return scan_history("r3", scope=self.scope, read_policy=self.read_policy, select_scope=self.select,
                            read_standard=self.standard, evaluate=self.evaluate, predecessor=self.predecessor,
                            successor=self.successor)

    def test_cover_fixture_returns_first_match_without_reading_older_png(self):
        result = self.scan()
        self.assertTrue(result.qualified)
        self.assertEqual(result.candidate, "r2")
        self.assertEqual(result.evaluations, [
            {"png": "r3", "legible": False, "uncropped": True},
            {"png": "r2", "legible": True, "uncropped": True},
        ])
        self.assertEqual(result.policy_sha256, sha256(self.policy).hexdigest())
        self.assertEqual(self.select.call_args_list, [call("r3"), call("r2")])
        self.predecessor.assert_called_once_with("r3")
        self.assertEqual(self.evaluate.call_args_list, [call(reg, {"render_width": 160}, self.policy)
                                                       for reg in ("r3", "r2")])

    def test_exhaustion_returns_last_evaluated_candidate(self):
        self.evaluate.side_effect = lambda reg, _, _policy: (False, {"png": reg})
        result = self.scan()
        self.assertFalse(result.qualified)
        self.assertEqual(result.candidate, "r1")
        self.assertEqual(len(result.evaluations), 3)

    def test_rejects_foreign_scope_before_reading_reference(self):
        self.select.side_effect = [self.scope, ("foreign", *self.scope[1:])]
        with self.assertRaisesRegex(ValueError, "scope"):
            self.scan()
        self.standard.assert_called_once_with("r3")

    def test_rejects_changed_reference_before_remeasurement(self):
        self.standard.side_effect = [({"render_width": 160}, ("first-read", format_))
                                     for format_ in ("PNG", "JPEG")]
        with self.assertRaisesRegex(ValueError, "reference"):
            self.scan()
        self.evaluate.assert_called_once()

    def test_rejects_unconfirmed_successor_and_cycle(self):
        self.successor.side_effect = lambda _reg: None
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.scan()
        self.select.assert_called_once_with("r3")
        self.select.reset_mock()
        self.predecessor.side_effect = lambda reg: reg
        self.successor.side_effect = lambda reg: reg
        with self.assertRaisesRegex(ValueError, "cycle"):
            self.scan()
        self.select.assert_called_once_with("r3")

    def test_rejects_policy_change_even_when_latest_passes(self):
        self.evaluate.side_effect = lambda reg, _, _policy: (True, {"png": reg})
        self.read_policy.side_effect = [self.policy, b"revised"]
        with self.assertRaisesRegex(ValueError, "policy changed"):
            self.scan()
        self.predecessor.assert_not_called()

    def test_unverified_latest_stops_before_looking_for_older_item(self):
        self.evaluate.side_effect = ValueError("unverified native evidence")
        with self.assertRaisesRegex(ValueError, "unverified"):
            self.scan()
        self.predecessor.assert_not_called()
        self.evaluate.side_effect = lambda reg, _, _policy: (None, {"png": reg})
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.scan()
        self.predecessor.assert_not_called()
