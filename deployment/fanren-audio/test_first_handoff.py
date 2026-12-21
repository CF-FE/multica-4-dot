from unittest import TestCase
from unittest.mock import Mock,patch
from uuid import uuid4

import first_handoff as h
import first_station as station
from first_episode import canonical,digest


class InputReview(TestCase):
    def test_missing_or_competing_receipt_never_releases(self):
        spec=dict(lead="a",reviewer="b",issue_id="i",enabled=True)
        packet=dict(schema="first-input-review/1",disabled_inputs=dict(spec,enabled=False),target_enabled=True,
                    target_sha256=digest(canonical(spec)),execution_permitted=False,
                    freeze=str(uuid4()),library_comment=str(uuid4()))
        rows=[dict(id=str(uuid4()),author_id="a",content=h.note(spec,"lead"))]
        with self.assertRaisesRegex(ValueError,"reviewer"):
            h.readback(packet,lambda *args:rows)
        rows.append(dict(rows[0],id=str(uuid4())))
        with self.assertRaisesRegex(ValueError,"duplicate lead"):
            h.readback(packet,lambda *args:rows)

    def test_one_target_not_its_future_receipts(self):
        frozen=dict(enabled=False,writer="a",grant_id="b",library_origin={"revision":"1"},
                    lead="c",library_reader="c",base_approvals={"narrator":"digest"})
        packet=dict(schema="first-input-review/1",disabled_inputs=frozen,target_enabled=True,
                    target_sha256=digest(canonical(dict(frozen,enabled=True))),execution_permitted=False)
        spec=h.proposed(packet)
        body=h.note(spec,"lead")
        self.assertEqual(body,"/note\n\nFIRST-INPUTS/1 "+packet["target_sha256"])
        self.assertFalse(frozen["enabled"])
        self.assertTrue(h.note(spec,"reviewer").startswith(body+"\nLIBRARY-SOURCE/1 "))
        self.assertEqual(body,h.note(dict(spec,evidence={"lead":"p"},selected={},decisions={}),"lead"))
        for change in (dict(writer="d"),dict(grant_id="x"),dict(enabled=True),dict(evidence={})):
            with patch.dict(frozen,change),self.assertRaises(ValueError):
                h.proposed(packet)

    def test_grant_pinned_not_new_id(self):
        spec=dict(grant_id=h.DECISIONS["C"][2],supply_receipt=h.first_division.DELIVERY,
                  valid_from=h.START,valid_until=h.END,reviewer=h.REVIEWER,issue_id=h.first_division.ISSUE)
        for wrong in (dict(grant_id=str(uuid4())),dict(valid_until="2031-01-01T00:00:00Z"),dict(reviewer="x")):
            with self.assertRaisesRegex(ValueError,"mandate"):
                h.mandate(dict(spec,**wrong),Mock())

    def test_station_uses_real_task_no_window_or_ticket(self):
        spec=dict(enabled=False,writer="a",writer_runtime="rt",issue_id="i",workspace_id="w",
                  project_id="p",lead="l",valid_from="2020-01-01T00:00:00Z",valid_until="2099-01-01T00:00:00Z")
        card=dict(id="i",workspace_id="w",project_id="p",assignee_id="a",assignee_type="agent",status="backlog")
        project=dict(id="p",workspace_id="w",lead_id="l",lead_type="agent")
        task=dict(id="r",agent_id="a",runtime_id="rt",workspace_id="w",issue_id="i",status="running")
        def read(*args):
            if args[0]=="project":return project
            return [task] if args[1]=="runs" else card
        g=Mock()
        g.resolve.return_value=(dict(agent="a",workspace="w",project="p",issue="i",task="r"),"hidden",[])
        waiting=station.inspect(spec,"r",read,g)
        self.assertFalse(waiting["guard_observed"])
        self.assertEqual(waiting["bindings"],{})
        g.resolve.assert_not_called()
        card["status"]="in_progress"
        with patch("role_window.inventory",side_effect=ValueError):
            result=station.inspect(spec,"r",read,g)
            self.assertEqual(result["bindings"],{"recording.claim":0,"recording.produce":0})
            self.assertEqual(result["schedule"]["status"],"unconfirmed")
            self.assertFalse(result["execution_permitted"] or result["media_access"] or result["reserved"])
            self.assertNotIn("hidden",str(result))
            with patch.dict(card,assignee_id="l"),self.assertRaises(ValueError):
                station.inspect(spec,"r",read,g)
            with patch.dict(task,runtime_id="old"),self.assertRaises(ValueError):
                station.inspect(spec,"r",read,g)
        g.request.assert_not_called()
