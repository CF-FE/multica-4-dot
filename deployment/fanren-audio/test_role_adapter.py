"""No network or tickets. The production plans are immutable fixtures, approvals below are synthetic."""
import json
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

import audio_cycle as cycle
import role_adapter as roles
from production_cycle.selection import reconcile


class RoleScopeTests(TestCase):
    def setUp(self):
        self.config = roles.scopes()
        self.issue, self.profile = next(iter(self.config["episodes"].items()))
        self.binding = self.profile["selection"]
        self.reg = self.binding["registration_id"]
        self.role = self.binding["role"]
        self.group = self.profile["groups"][self.role]
        self.group["authorization"] = "prepare_only"
        self.host = Mock(issue=self.issue)
        self.host.site.unit_id = self.binding["unit_id"]

    def measurement(self, edited):
        units = self.binding["units"]
        frames = self.binding["units"]*5600 if edited else self.binding["units"]*9000
        return dict(standard=dict(unit="han_character", reference_id="C001", reference_units=47,
                                  reference_effective_frames=262800, reference_sample_rate_hz=24000,
                                  minimum_ratio_bps=7500, detector=dict(kind="sample_peak",
                                  threshold_pcm16="327.68", method="sample_peak")),
                    artifact_sha256=self.binding["sha256" if edited else "raw_sha256"],
                    unit="han_character", unit_count=units, frozen_units=units, sample_rate_hz=24000,
                    effective_frames=frames, actual_ratio_bps=units*262800*10000//(47*frames),
                    count_basis="text_estimate", status="meets_minimum" if edited else "below_minimum")

    def fixture(self):
        return dict(voice=self.group["voice"], adopted=self.binding["sha256"],
                    raw=self.measurement(False), edited=self.measurement(True),
                    targets={k: dict(native="READY", occupied=False, unresolved=True, preset="Ryan", seed=960901)
                             for k in self.group["targets"]})

    def gate(self, live, blockers=None):
        return roles.group_result(self.issue, self.profile, self.role, live, blockers or [])

    def approve_fixture(self, live):
        scope = self.gate(live)["scope_id"]
        self.group.update(authorization="reviewed", scope_id=scope, approval={"id": "test-authority"},
                          verification={"id": "test-review"},
                          checks=dict(artifact_sha256=self.binding["sha256"], version=self.binding["version"],
                                      spoken_units=self.binding["units"], words="verified", voice="verified",
                                      representative="verified", seams="verified"))

    def test_scopes_never_grant_from_overall_listening(self):
        self.assertEqual(sorted(len(g["targets"]) for p in self.config["episodes"].values()
                                for g in p["groups"].values()), [1, 7, 8])
        self.assertEqual(self.gate(self.fixture())["eligible_slot_ids"], [])
        self.assertIn("recording_on_hold", self.gate(self.fixture())["holds"])

    def test_repaired_representative_can_only_narrow_a_verified_native_plan(self):
        live = self.fixture()
        self.approve_fixture(live)
        slots = list(live["targets"])
        live["targets"][slots[0]]["occupied"] = True
        live["targets"][slots[1]]["native"] = "AWAITING_CONTRACT"
        gate = self.gate(live)
        self.assertEqual(gate["representative_gate"]["status"], "edited_representative_pass")
        self.assertEqual(gate["eligible_slot_ids"], slots[2:])
        self.assertFalse(gate["recording_authorized"])
        self.assertFalse(self.gate(live, ["prior"])["eligible_slot_ids"])
        self.group["authorization"] = "prepare_only"
        self.assertFalse(self.gate(live)["eligible_slot_ids"])

    def test_scope_drift_and_known_defects(self):
        live = self.fixture()
        self.approve_fixture(live)
        self.group["checks"]["spoken_units"] -= 1
        self.assertFalse(self.gate(live)["eligible_slot_ids"])
        self.group["checks"]["spoken_units"] += 1
        self.group["checks"]["seams"] = "fail"
        self.assertFalse(self.gate(live)["eligible_slot_ids"])
        for key in ("raw", "edited"):
            bad = deepcopy(live)
            bad[key]["artifact_sha256"] = "b"*64
            with self.assertRaises(ValueError):
                self.gate(bad)
        with self.assertRaises(ValueError):
            roles.group_result("other", self.profile, self.role, live, [])

    def test_new_grant_does_not_inherit_another_reviews_scope(self):
        self.approve_fixture(self.fixture())
        v = self.group["verification"]
        a = {"content": "FANREN-ROLE/1 "+json.dumps(dict(kind="representative",
             scope_id=self.group["scope_id"], review=v["id"]))}
        v["content"] = "FANREN-ROLE/1 "+json.dumps(dict(kind="verification",
                        scope_id=self.group["scope_id"], **self.group["checks"]))
        roles.validate_attestations(self.group, a, v)
        with self.assertRaises(ValueError):
            roles.validate_attestations(self.group, a, dict(v, content=v["content"]+"\n"+v["content"]))

    def test_selected_before_measurement_or_followup(self):
        result = {"status": "adopted_existing"}
        with patch.object(roles, "inspect", return_value=result), patch.object(cycle, "recheck") as measure:
            self.assertEqual(cycle.Owner.pace_hold(self.host, self.reg), result)
            self.assertEqual(cycle.Owner.followup(self.host, self.reg), result)
            self.assertEqual(cycle.Owner.listen(self.host, result), result)
            self.assertEqual(cycle.Owner.listen(self.host, dict(status="listening_required",
                             registration_id=self.reg)), result)
            self.assertEqual(cycle.AudioDispatch(self.host, dict(registration_id=self.reg)).reserve(None).result, result)
            measure.assert_not_called()
            for method in ("dispatch_marker", "execute", "listen", "schedule", "post"):
                getattr(self.host, method).assert_not_called()

    def test_other_registration_same_scope_and_read_failure(self):
        self.assertEqual(roles.selected(self.host, "earlier")["status"], "reconcile")
        with patch.object(roles, "inspect", side_effect=TimeoutError):
            self.assertEqual(cycle.Owner.pace_hold(self.host, self.reg)["status"], "reconcile")
        self.host.site.unit_id = "11-07:P013"
        self.assertEqual(roles.selected(self.host, "other")["reason"], "role_scope_held")
        self.host.site.unit_id = "11-07:P001"
        self.assertIsNone(roles.selected(self.host, "other"))
        self.host.issue = "foreign"
        with self.assertRaises(ValueError):
            roles.selected(self.host, self.reg)

    def test_live_artifact_must_agree_with_owner_receipt(self):
        observed = dict(receipt_sha256=self.binding["receipt_sha256"], adopted=self.binding["sha256"],
                        artifact_sha256=self.binding["sha256"], raw_sha256=self.binding["raw_sha256"], source_job=1)
        self.assertEqual(reconcile(self.binding, observed)["status"], "adopted_existing")
        for key in ("receipt_sha256", "adopted", "artifact_sha256", "raw_sha256"):
            with self.assertRaises(ValueError):
                reconcile(self.binding, dict(observed, **{key: "a"*64}))
