"""Exercise the real eligibility join separately from Win execution and the schedule."""
from unittest import TestCase
from unittest.mock import MagicMock, patch
from copy import deepcopy

import audio_cycle  # Set up the shared production_cycle import path for standalone discovery.
import role_adapter
from role_first import binding, ready_for_first, ready_for_take, check_grant
from role_record import record


class TestFirst(TestCase):
    def setUp(self):
        self.config = role_adapter.scopes()
        self.issue, self.profile = next(iter(self.config["episodes"].items()))
        self.slot = next(iter(self.profile["groups"]["C139"]["targets"]))
        self.group = self.profile["groups"]["C139"]
        self.item = dict(native="AWAITING_FIRST_ADOPTION", preset="Ryan", seed=960901, occupied=False,
                         unresolved=True, claim={"status":"unclaimed"})

    def test_old_reference_or_unknown_never_claims(self):
        for iid, p in self.config["episodes"].items():
            for group in p["groups"].values():
                for slot in (group["representative"], group["first"]):
                    with self.assertRaises(ValueError):
                        binding(self.config, iid, slot)
        self.assertTrue(ready_for_first(self.group, self.item))
        for field, value in (("occupied",True), ("unresolved",False), ("native","READY"),
                             ("seed",960903), ("claim",dict(status="reconcile")), ("claim",dict(status="complete"))):
            self.assertFalse(ready_for_first(self.group, dict(self.item, **{field:value})))

    def test_freeze_identifier_and_single_budget(self):
        claims = [binding(self.config, i, s) for i, p in self.config["episodes"].items()
                  for g in p["groups"].values() for s in g["targets"]]
        self.assertEqual(len({c["registration_id"] for c in claims}), 16)
        self.assertTrue(all(c["maximum_attempts"] == 1 for c in claims))
        self.assertEqual([c["seed"] for c in claims if c["slot_id"].startswith("T032_")], [960903])
        self.assertEqual(claims[0], binding(deepcopy(self.config),self.issue,self.slot))

    def test_reject_grant_for_another_group(self):
        pin = self.profile["grant"]
        for marker in ('{}', '{}\nFANREN-ROLE-FIRST/1 {}'):
            with self.assertRaises(ValueError):
                check_grant(self.config, self.issue, dict(pin, revision=1,content='FANREN-ROLE-FIRST/1 '+marker))

    def test_only_four_held_sources_can_advance_once(self):
        seen = {}
        for issue, profile in self.config["episodes"].items():
            for role, group in profile["groups"].items():
                for slot in group["targets"]:
                    original = binding(self.config, issue, slot, first=True)
                    new = binding(self.config, issue, slot)
                    source = profile["retake"]["sources"].get(slot)
                    if not source:
                        self.assertEqual(original, new)
                        self.assertFalse(ready_for_take(profile, group, slot, self.item))
                        continue
                    seen[slot] = new["seed"]
                    self.assertEqual(source["registration_id"], original["registration_id"])
                    self.assertNotEqual(original["registration_id"], new["registration_id"])
                    self.assertEqual(new, dict(original, registration_id=new["registration_id"],
                                               grant_id=profile["retake"]["grant"]["id"]))
                    old = dict(source, status="complete", disposition="quality_hold",
                               job=dict(actual_exit_code=0, own_job_active_processes_after=0),
                               integrity=dict(status="technical_hold"))
                    item = dict(self.item, first_claim=old)
                    self.assertTrue(ready_for_take(profile, group, slot, item))
                    for change in [dict(occupied=True), dict(unresolved=False),
                                   *(dict(claim=dict(status=s)) for s in ("reconcile", "complete", "before_model"))]:
                        self.assertFalse(ready_for_take(profile, group, slot, dict(item, **change)))
                    for key in (*source, "status", "disposition"):
                        with self.assertRaises(ValueError):
                            ready_for_take(profile, group, slot, dict(item, first_claim={**old, key:"changed"}))
        self.assertEqual(seen, {"T026_000_021":960901,"T030_000_068":960901,
                                "T033_000_052":960901,"T032_000_100":960903})

    @patch("role_record.fcntl.flock")
    @patch("role_record.inspect")
    @patch("role_record.Owner")
    def test_only_unclaimed_slot_can_reach_take(self, cls, inspect, lock):
        inspect.return_value = dict(status="adopted_existing", groups=[dict(
            targets={self.slot:self.item, "prior":{"claim":{"status":"complete"}}}, eligible_slot_ids=[self.slot])])
        root = MagicMock()
        record(root,"revision",self.issue)
        cls.return_value.take.assert_called_once_with(self.slot)
        cls.return_value.take.reset_mock()
        with self.assertRaises(ValueError):
            record(root,"revision",self.issue,"prior")
        self.item["claim"]["status"]="reconcile"
        with self.assertRaises(ValueError):
            record(root,"revision",self.issue)
        cls.return_value.take.assert_not_called()


    def test_segment_grant_does_not_reopen_whole_turns(self):
        from role_first import check_segments
        import json
        b = self.profile["segments"]
        expected = dict(workspace_id=self.config["workspace_id"],project_id=self.config["project_id"],
                        issue_id=self.issue,owner_id=self.config["owner"],freeze_sha256=self.profile["freeze_sha256"],
                        retake=self.profile["retake"]["grant"]["id"],voice=self.group["voice"],sources=b["sources"],
                        parts=b["parts"],maximum_attempts_per_segment=1,automatic_topup=False)
        def grant():
            return dict(b["grant"],revision=1,content="FANREN-ROLE-SEGMENTS/1 "+
                        json.dumps(expected,sort_keys=True,separators=(",",":")))
        check_segments(self.config,self.issue,grant())
        ids = set()
        for key,part in b["parts"].items():
            current = binding(self.config,self.issue,key)
            ids.add(current["registration_id"])
            self.assertEqual(current["maximum_attempts"],1)
            self.assertNotEqual(current["registration_id"],binding(self.config,self.issue,part["parent"])["registration_id"])
            held = dict(b["sources"][part["parent"]],status="complete",disposition="quality_hold",
                        job=dict(actual_exit_code=0,own_job_active_processes_after=0),integrity=dict(status="technical_hold"))
            item = dict(self.item,claim=held,segments={key:dict(status="unclaimed")})
            self.assertTrue(ready_for_take(self.profile,self.group,key,item))
            self.assertFalse(ready_for_take(self.profile,self.group,key,dict(item,occupied=True)))
            item["segments"][key]["status"]="complete"
            self.assertFalse(ready_for_take(self.profile,self.group,key,item))
            held["terminal_sha256"]="wrong"
            with self.assertRaises(ValueError):
                ready_for_take(self.profile,self.group,key,item)
        self.assertEqual(len(ids),5)
        expected["maximum_attempts_per_segment"]=2
        with self.assertRaises(ValueError):
            check_segments(self.config,self.issue,grant())
        expected["maximum_attempts_per_segment"]=1
        b["parts"].pop("T033_008_035")
        with self.assertRaises(ValueError):
            check_segments(self.config,self.issue,grant())
