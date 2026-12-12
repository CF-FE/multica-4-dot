import unittest
from copy import deepcopy
from audio_cycle import advance, dispatch, successor, Conflict


class Fixture:
    def pace_hold(self, reg):
        return None

    def check_policy(self):
        pass

    def __init__(self):
        self.candidate = None
        self.events = []
        self.checks = []
        self.receipt = {"status": "unclaimed"}
        self.available = True
        self.window = None
        self.marker = False
        self.authorized = True

    def find_successor(self, prior):
        return self.candidate

    def plan(self, prior, direction):
        if not self.authorized:
            raise Conflict("withdrawn")
        return dict(artifact=prior, direction=direction)

    def freeze(self, plan):
        self.events.append("freeze")
        self.candidate = "new-" + plan["artifact"]
        return self.candidate

    def resume(self, reg):
        self.events.append("resume")
        return reg

    def check(self, coords):
        return self.receipt

    def ticket(self, reg):
        self.checks.append(reg)
        return self.available

    def open_window(self, coords):
        return self.window

    def dispatch_marker(self, coords, window):
        if self.marker:
            raise Conflict("reconcile")
        self.marker = True
        return "dispatch"

    def execute(self, coords, comment):
        self.events.append("submit")
        self.receipt = {"status": "complete", "job_id": coords["registration_id"]}
        raise TimeoutError("lost reply")


class CycleTests(unittest.TestCase):
    def test_three_successors_no_second_call_after_lost_ack(self):
        prior = "old"
        host = Fixture()
        for version in range(3):
            host.candidate = None
            host.marker = False
            host.receipt = {"status": "unclaimed"}
            host.window = str(version)
            reg = advance(host, prior, f"adjust {version}")
            self.assertNotEqual(reg, prior)
            self.assertEqual(advance(host, prior, "different input"), reg)
            coords = {"registration_id": reg}
            self.assertEqual(dispatch(host, coords)["status"], "complete")
            self.assertEqual(dispatch(host, coords)["status"], "complete")
            prior = reg
        self.assertEqual(host.events.count("submit"), 3)
        self.assertEqual(host.events.count("freeze"), 3)

    def test_wait_and_revocation_do_not_consume(self):
        host = Fixture()
        host.authorized = False
        with self.assertRaises(Conflict):
            advance(host, "old", "different")
        self.assertEqual(dispatch(host, {"registration_id":"r"})["status"], "waiting_window")
        host.window = "w"
        host.available = False
        with self.assertRaises(Conflict):
            dispatch(host, {"registration_id":"r"})
        self.assertFalse(host.events)

    def test_unknown_and_prior_marker_never_replayed(self):
        host = Fixture()
        host.receipt = {"status": "reconcile"}
        self.assertEqual(dispatch(host, {})["status"], "reconcile")
        host.receipt = {"status": "unclaimed"}
        host.window = "w"
        host.marker = True
        with self.assertRaises(Conflict):
            dispatch(host, {"registration_id":"r"})
        self.assertFalse(host.events)

    def test_version_derived_from_source_and_scope_preserved(self):
        source = {"facts": {"line_text": "原词", "voice_reference": "原声", "segments": ["原词"],
                           "max_generation_per_segment": 1, "retake_instruction": "old",
                           "speed_standard": {"slots": [{"slot_id":"S"}]}, "prior_direct_outcome": {}},
                  "target_version":"version-1", "origin": {"issue_id": "i"}, "unit_id": "11-10:P028"}
        before = deepcopy(source)
        versions = set()
        for i in range(3):
            reg = str(i)
            new = successor(source, reg, "permission", "review", "new "+reg)
            self.assertEqual(new["facts"]["segments"], ["原词"])
            self.assertEqual(new["facts"]["voice_reference"], "原声")
            self.assertNotIn("prior_direct_outcome", new["facts"])
            self.assertEqual(new["facts"]["max_generation_per_segment"],1)
            self.assertEqual(new["target_version"], successor(source, reg, "permission", "review","other")["target_version"])
            versions.add(new["target_version"])
        self.assertEqual(len(versions), 3)
        self.assertEqual(source, before)
        with self.assertRaises(Conflict):
            successor(source, "id", "p", "r", "old")

    def test_wakeup_reuses_source_and_ignores_ineligible(self):
        from audio_cycle import Owner
        from unittest.mock import Mock
        from pathlib import Path
        host = Mock(root=Path("/test"),issue="i",agent="owner",run="r")
        host.parent = "p"
        host.bridge.managed.KINDS = {"managed_private_retake"}
        host.pilot.confirmed_registration.return_value = dict(first_effective_action=None,application={
            "effective_candidate_id":"retake-segment"})
        host.pilot.speed_ticket.return_value = None
        self.assertEqual(Owner.followup(host,"reg")["status"],"not_ready")
        host.native.assert_not_called()
        host.pilot.speed_ticket.return_value = dict(ticket_kind="managed_private_retake", workspace_id="w",
            project_id="p", issue_id="i", registration_id="reg", target_revision=1, slot_ids=["t"])
        host.check.return_value={"status":"unclaimed"}
        host.private_hold.return_value=None
        host.thread.comments={}
        items = []
        def native(*args):
            if args[2] == "list":
                return list(items)
            self.assertEqual(args[args.index("--on-timeout")+1],"wake")
            self.assertEqual(args[args.index("--expires-in")+1],"10m")
            row = dict(id="w",instruction=args[-1],agent_id="owner",source_agent_id="owner",filter_task_id="r")
            items.append(row)
            return row
        host.native.side_effect = native
        self.assertEqual(Owner.followup(host,"reg")["status"],"scheduled")
        self.assertEqual(Owner.followup(host,"reg")["status"],"existing_wakeup")
        self.assertEqual(len(items),1)

    def test_ledger_exit_two_only_for_unknown_or_closed(self):
        from audio_cycle import checked_json
        from unittest.mock import patch, Mock
        with patch("subprocess.run", return_value=Mock(returncode=2, stdout='{"status":"reconcile"}')) as run:
            self.assertEqual(checked_json(["bridge"],check_ledger=True)["status"],"reconcile")
            run.return_value.stdout='{"status":"unclaimed"}'
            with self.assertRaises(Conflict):
                checked_json(["bridge"],check_ledger=True)

    def test_install_reentry_rollback_and_foreign_launcher(self):
        import tempfile, contextlib, io
        from pathlib import Path
        from hashlib import sha256
        from install_owner import deploy, ANCHOR
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root=Path(tmp).resolve()
            original=b"#!/bin/sh\n"+ANCHOR+b"exit 0\n"
            base=sha256(original).hexdigest()
            run=root/"run"
            run.write_bytes(original)
            for mode in ("install","install","verify","rollback"):
                deploy(root,mode,base)
            self.assertEqual(run.read_bytes(),original)
            run.write_bytes(original+b"# change")
            with self.assertRaises(ValueError):
                deploy(root,"install",base)

    def test_inactive_catalogue_ignores_delayed_events(self):
        from audio_cycle import eligible_event
        import tempfile, sqlite3, json, os
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ,MULTICA_AGENT_ID="owner"):
            root=Path(tmp)
            with sqlite3.connect(root/"source.sqlite3") as db:
                db.execute("CREATE TABLE fanren_outcome_units(id TEXT,snapshot TEXT)")
                db.execute("INSERT INTO fanren_outcome_units VALUES (?,?)",("r",json.dumps(
                    dict(scene="audio.targeted-rework",project_id="p",task_id="i",unit_id="u"))))
            folder=root/"audio-speed-bridge"
            folder.mkdir()
            for start,allowed in [(None,False),("2100-01-01T00:00:00Z",False),("2025-01-01T00:00:00Z",True)]:
                (folder/"audio-speed-bridge.json").write_text(json.dumps(dict(audio_managed_profiles={
                    "enabled_at":start,"bindings":[dict(issue_id="i",unit_id="u")]})))
                self.assertEqual(eligible_event(root,"r",dict(lead_id="owner",project_id="p")),allowed)

    def test_renew_only_for_current_independent_measured_failure(self):
        from audio_cycle import Owner
        from datetime import datetime
        from pathlib import Path
        from unittest.mock import Mock
        host=Mock(root=Path("/test"),issue="issue",agent="agent",run="run")
        host.parent="thread"
        host.find_successor.return_value=None
        host.pilot.confirmed_registration.return_value={"first_effective_action":{"occurred_at":"x"}}
        host.prep={"reviewer_id":"independent"}
        host.runtime.instant=datetime.fromisoformat
        host.cutover.return_value="2026-12-11T06:15:00Z"
        reference={"revision":1,"registration_id":"reg"}
        observation={"outcome":"not_met","verification":{"event_id":"review"},
                     "recorded_at":"2026-12-11T06:15:00Z"}
        state={"reference":reference,"status":"not_met"}
        exact={"reference":reference,"observation":observation,"current":True}
        host.pilot.current.side_effect=lambda reg,url: state if url=="/outcome" else exact
        self.assertEqual(Owner.followup(host,"reg")["status"],"historical")
        observation["recorded_at"]="2026-12-11T06:15:01Z"
        exact["current"]=False
        self.assertEqual(Owner.followup(host,"reg")["status"],"outdated")
        exact["current"]=True
        review={"checks":{"target_defect":"fail"}}
        host.thread.receipt.return_value=(review,"timestamp")
        self.assertEqual(Owner.followup(host,"reg")["status"],"not_speed")
        host.native.assert_not_called()
        review["speed_measurement"]={"reference_id":"frozen"}
        host.pace_hold.return_value=None
        host.native.return_value=[dict(agent_id="agent",source_agent_id="agent",
                                      instruction="FANREN-CYCLE/1 renew reg",id="w")]
        self.assertEqual(Owner.followup(host,"reg")["status"],"existing_wakeup")
        host.thread.receipt.assert_called_with("review","verification","independent")
        result = dict(status="listening_required", registration_id="older")
        host.pace_hold.return_value = result
        host.listen.return_value = dict(result, handoff="scheduled")
        self.assertEqual(Owner.followup(host,"reg")["registration_id"],"older")
        host.listen.assert_called_once_with(result)
        host.find_successor.return_value="new"
        self.assertEqual(Owner.followup(host,"reg")["status"],"already_continued")
        host.native.assert_called_once()

    def test_failure_preserves_stage_without_printing_raw_output(self):
        from audio_cycle import checked_json
        from unittest.mock import patch, Mock
        with patch("subprocess.run",return_value=Mock(returncode=2,stderr="secret input timed out after 25 seconds")):
            with self.assertRaisesRegex(Conflict,"timed out after 25 seconds") as error:
                checked_json(["python"])
            self.assertNotIn("secret",str(error.exception))

    def test_only_idempotent_read_transport_failure_can_retry(self):
        from audio_cycle import ReadClient
        from unittest.mock import Mock
        import httpx
        client=Mock()
        reader=ReadClient(client)
        client.request.side_effect=[httpx.ConnectTimeout("tls"),"ok"]
        self.assertEqual(reader.get("/original"),"ok")
        self.assertEqual(client.request.call_count,2)
        self.assertEqual(client.request.call_args_list[0],client.request.call_args_list[1])
        with self.assertRaises(Conflict):
            reader.request("POST","/original")
        client.request.reset_mock()
        client.request.side_effect=httpx.ReadTimeout("unknown")
        with self.assertRaises(Conflict):
            reader.get("/original")
        self.assertEqual(client.request.call_count,2)
        client.request.reset_mock()
        client.request.side_effect=httpx.UnsupportedProtocol("invalid")
        with self.assertRaisesRegex(Conflict,"UnsupportedProtocol"):
            reader.get("/original")
        self.assertEqual(client.request.call_count,1)
