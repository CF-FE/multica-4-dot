"""Exercise actual staged Pilot, Mac/Win profile contract and isolated Windows slot ledger."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
from unittest.mock import patch

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("release", type=Path, nargs="?", help="isolated candidate tree, otherwise use the installed read-only code")
here = Path(__file__).resolve().parent
root = parser.parse_args().release
if root:
    root = root.resolve()
    sys.path[:0] = [str(here), str(root/"registrar/tests"), str(root/"win/candidate")]
else:
    host = Path("/Users/ghy/.config/decision-service/fanren-cover")
    settings = json.loads((here/"settings.json").read_bytes())
    manifest = json.loads((here/"release/manifest.json").read_bytes())
    scripts = host/settings["scripts"]
    bridge = host/"audio-speed-bridge"
    for file, digest in [(scripts/"cover_outcome.py", manifest["registrar/cover_outcome.py"]["after"]),
                         (bridge/"audio_speed_slots.py", manifest["win/audio_speed_slots.py"]["after"]),
                         (bridge/"audio_managed_profiles.py", sha256((here/"release/common/audio_managed_profiles.py").read_bytes()).hexdigest())]:
        actual = sha256(file.read_bytes()).hexdigest()
        if file.name=="cover_outcome.py" and actual!=digest:
            cover=json.loads((here.parent/"fanren-cover/registrar/manifest.json").read_bytes())[file.name]
            if cover["before"]==digest and actual in (cover["after"],
                    "22b3b6c5b3286fd61dbad7bd5b727066e47b4c746f00ca919fbb9c16d45dcc1a",
                    # CLOU-121 P023 R5 host projection, reviewed 3170c650.
                    "5a22fa698b08cfdf4b778d58061a5fc0c0c8b0428f23889ff316c45af88dae47"):
                continue
        if file.name == "audio_speed_slots.py" and actual != digest:
            sys.path.insert(0,str(here))
            import install_guard
            if install_guard.deploy(host, "verify")["callback"] == actual:
                continue
        if actual != digest:
            raise SystemExit(f"release mismatch: {file.name}")
    sys.path[:0] = [str(here), str(here/"release/registrar/tests"),str(scripts),str(host/settings["runtime"]),str(bridge)]
import audio_managed_profiles as profiles
from audio_speed_slots import SpeedSlots, request_ticket, verify_ticket_reply
import test_audio_managed_tickets as fixture
from audio_cycle import Owner, successor
from types import SimpleNamespace
import cover_outcome


def refused(call):
    try:
        call()
    except ValueError:
        return
    raise AssertionError("a conflicting scope was accepted")


def replay():
    case = fixture.ManagedTicketsTest()
    case.setUp()
    try:
        binding = dict(issue_id=fixture.ISSUE, unit_id="11-10:P028", slot_id=fixture.SLOT,
                       transcript_revision="v2", transcript_sha256="b"*64,
                       line_sha256=sha256("原词".encode()).hexdigest(), profile="episode",
                       voices={name: "Dylan/990004" for name in profiles.KINDS},
                       excluded_registrations=[fixture.PRIOR], excluded_versions=["v2-P028-prior"])
        policy = dict(project_id=fixture.PROJECT, workspace_id=fixture.WORKSPACE, owner_id=fixture.OWNER,
                      audio_managed_profiles=dict(enabled_at=fixture.ACTIVATION, bindings=[binding]))
        baseline = deepcopy((policy, case.pilot.policy))
        ledger = case.checkpoint.with_name("slots.sqlite")
        prior = fixture.PRIOR
        source = deepcopy(case.previous)
        source["facts"]["speed_standard"] = case.speed["facts"]["speed_standard"]
        grants = set()
        host = object.__new__(Owner)
        host.pilot = case.pilot
        def thread(site):
            value = case.thread(site)
            value.comments = {}
            return value
        host.pilot.thread = thread
        host.agent = fixture.OWNER
        host.runtime = cover_outcome
        host.bridge = SimpleNamespace(managed=profiles)
        host.bridge_config = policy
        # No native writes, external requests or real microphone/model calls.
        host.assert_run = lambda: None
        # Synthetic tickets have no WAV. Real-file rechecks are exercised separately.
        host.pace_hold = lambda reg: None
        host.open_window = lambda coords: None
        host.check = lambda coords: dict(coords, status=(
            "complete" if SpeedSlots(ledger).lookup_execution(coords) else "unclaimed"))

        for index in range(3):
            uid = fixture.uid(100+index)
            instruction = f"第 {index+1} 轮独审后调整语气与节奏"
            source = successor(source,prior,fixture.ref(fixture.APPROVAL),fixture.ref(fixture.EXECUTION),instruction)
            proof = deepcopy(case.speed_proof)
            proof["authority_key"] = fixture.uid(200+index)
            proof["renewal"].update(adjustments={"0":instruction},source_registration_id=prior,
                                    artifact_sha256=sha256(prior.encode()).hexdigest())
            case.put(uid,source,proof)
            site = dict(workspace_id=fixture.WORKSPACE,project_id=fixture.PROJECT,
                        issue_id=fixture.ISSUE,registration_id=uid,target_revision=2,slot_id=fixture.SLOT)
            with patch("cover_outcome.speed_authorization", return_value=proof):
                ticket = case.pilot.speed_ticket(uid)
                assert ticket and ticket == case.pilot.speed_ticket(uid)
                assert host.resume(uid) == dict(site, status="waiting_window")
                assert host.find_successor(prior) == uid
            profiles.checked_ticket(policy,site,ticket)
            for mutation in (dict(slot_ids=["other"]),dict(grant_id=fixture.uid(702)),dict(issue_id=fixture.uid(82)),
                             dict(scope=dict(ticket["scope"],voice_reference="other")),dict(artifact_version="v2-P028-prior")):
                refused(lambda:profiles.checked_ticket(policy,site,dict(ticket,**mutation)))
            revoked = deepcopy(policy)
            revoked["audio_managed_profiles"]["enabled_at"] = None
            refused(lambda:profiles.checked_ticket(revoked,site,ticket))
            execution = dict(site,run_id=fixture.uid(300+index),comment_id=fixture.uid(400+index))
            request = request_ticket(execution)
            now = datetime.now(timezone.utc)
            window = dict(status="open",window_id=fixture.uid(500+index),run_id=execution["run_id"],
                          not_before=(now-timedelta(seconds=5)).isoformat(),expires_at=(now+timedelta(minutes=2)).isoformat())
            reply = json.loads(json.dumps(dict(ticket=ticket,window=window,request=request)))
            verified = verify_ticket_reply(request,reply)
            slots = SpeedSlots(ledger, lambda _:verified)
            with patch('audio_speed_slots.protected', create=True, side_effect=lambda a,t,r,effect: effect()):
                claim = slots.claim(uid,fixture.SLOT,execution=execution)
            assert claim["status"]=="claimed"
            # Simulate a process dying before acknowledging the first claim.
            recovered = SpeedSlots(ledger).lookup_execution(site)
            assert recovered["action_key"]==claim["action_key"]
            assert slots.claim(uid,fixture.SLOT,execution=execution)["status"]=="existing"
            grants.add(claim["grant_id"])
            # A held slot can still be reconciled after shutdown without another ticket.
            with patch.object(case.pilot,"speed_ticket",side_effect=AssertionError("duplicate write path")):
                assert host.resume(uid)["status"] == "complete"
            case.put(uid,source,proof,executed=True)
            assert case.pilot.speed_ticket(uid) is None
            prior = uid
        assert baseline == (policy,case.pilot.policy)
        with sqlite3.connect(ledger) as db:
            assert db.execute("SELECT count(*) FROM audio_speed_slot_claims").fetchone()[0] == len(grants) == 3
        print("PASS 3 versions / 3 claims / 3 lost-ACK recoveries / 0 config changes / 0 model calls")
    finally:
        case.doCleanups()


if __name__ == "__main__":
    replay()
