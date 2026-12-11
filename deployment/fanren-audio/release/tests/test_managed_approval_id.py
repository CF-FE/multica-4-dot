"""Exercise managed issuance and the real supervised input path without audio execution."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID

HERE = Path(__file__).resolve().parent
CODE = Path(sys.argv.pop(1)).resolve()
sys.path.insert(0, str(CODE))
LIVE_WIN = Path(sys.argv.pop(1)) if len(sys.argv) > 1 else None
bridge = importlib.import_module("audio_speed_bridge")
managed = bridge.managed
from audio_speed_slots import SpeedSlots, action_key, slot_request

def uid(n):
    return str(UUID(int=n))


def fixture(profile_index, version=None, *, kind=None):
    name = "both-kinds-policy.json" if kind else "policy-fixture.json"
    policy = json.loads((HERE / name).read_bytes())
    binding = policy[managed.CONTROL_KEY]["bindings"][profile_index]
    number = (125, 122)[profile_index]
    scope = json.loads((HERE / f"original-scope-{number}.json").read_bytes())
    instruction = "句尾收住拖音，保留完整问意。"
    scope["retake_instruction"] = instruction
    if kind is None:
        kind, = binding["voices"]
    scope["voice_reference"] = binding["voices"][kind]
    if kind == "managed_speed_renewal":
        scope["speed_adjustments"] = {"0": instruction}
    else:
        scope.pop("speed_adjustments", None)
    site = {k: policy[k] for k in ("workspace_id", "project_id")}
    site.update(issue_id=binding["issue_id"], slot_id=binding["slot_id"], registration_id=uid(1000 + number), target_revision=2)
    ticket = {k: v for k, v in site.items() if k != "slot_id"}
    ticket.update(thread_id=uid(54), producer_id=policy["owner_id"], unit_id=binding["unit_id"],
                  artifact_version=version or f"fixture-v{number}", registration_revision=4, frozen_at="2026-12-11T08:00:01Z",
                  scope=scope, slot_ids=[site["slot_id"]], indexes=[0], adjustments={"0": instruction}, reuse={},
                  source_registration_id=binding["excluded_registrations"][-1], artifact_sha256="8"*64, ticket_kind=kind)
    if kind == "managed_private_retake":
        ticket.update(approval_request_id=uid(33), approval_ref=f'decision-service:{site["project_id"]}:approval:{uid(33)}')
    ticket["grant_id"] = managed.source_grant(ticket, site["slot_id"])
    return policy, binding, site, ticket


class Permit(unittest.TestCase):
    def setUp(self):
        self.policy, self.binding, self.site, self.ticket = fixture(0)

    def accept(self, ticket=None, site=None, policy=None):
        site = site or self.site
        return bridge.allow_execution(policy or self.policy, site["issue_id"], ticket or self.ticket, site=site)

    def test_existing_profiles_require_and_accept_the_two_expected_kinds(self):
        for index in range(2):
            for kind in sorted(managed.KINDS):
                with self.subTest(index=index, kind=kind):
                    p, b, s, t = fixture(index, kind=kind)
                    bridge.check_execution_site(p, s)
                    self.assertEqual(self.accept(t, s, p), b)
        self.assertEqual(len(managed.catalog(self.policy)["profiles"]),2)
        shown, = managed.catalog(self.policy,self.site["issue_id"])["profiles"]
        self.assertNotIn("profile", shown)

    def test_closed_cutover_old_and_unknown(self):
        for ts in ("2026-12-11T08:00:00Z","2026-12-11T07:59:59Z"):
            with self.subTest(ts=ts), self.assertRaisesRegex(ValueError,"cutover"):
                self.accept(dict(self.ticket,frozen_at=ts))
        old = dict(self.ticket,artifact_version=self.binding["excluded_versions"][-1])
        with self.assertRaisesRegex(ValueError,"cutover"):
            self.accept(old)
        p = deepcopy(self.policy)
        p[managed.CONTROL_KEY]["enabled_at"] = None
        with self.assertRaisesRegex(ValueError, "closed for"):
            self.accept(policy=p)
        other = dict(self.site, issue_id=uid(8))
        with self.assertRaisesRegex(ValueError, "closed for"):
            self.accept(dict(self.ticket,issue_id=uid(8)),other)
        ignored = dict(self.site,registration_id=self.binding["excluded_registrations"][-1])
        with self.assertRaisesRegex(ValueError, "closed for"):
            self.accept(dict(self.ticket,registration_id=ignored["registration_id"]), ignored)
        with self.assertRaises(ValueError):
            bridge.allow_execution(self.policy,bridge._p005.ISSUE,self.ticket,site=dict(self.site,issue_id=bridge._p005.ISSUE))

    def test_ticket_paths_wrong_voice_scope_and_split_rejected(self):
        for field in ("model_path","continuation","code","script"):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,"ticket fields"):
                self.accept(dict(self.ticket,**{field:"ignored"}))
        for override in (dict(voice_reference="other/Dylan/990004"),dict(line_text="改字"),dict(max_generation_per_segment=True),
                         dict(transcript_revision="v3"),dict(segments=["第一段","第二段"])):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.accept(dict(self.ticket,scope=dict(self.ticket["scope"],**override)))
        for override in (dict(grant_id=uid(12)),dict(indexes=[False]),dict(indexes=[1]),dict(reuse={"0":"older audio"})):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.accept(dict(self.ticket,**override))
        with self.assertRaisesRegex(ValueError,"dispatch site"):
            bridge.allow_execution(self.policy,self.site["issue_id"],self.ticket)

    def test_private_source_is_bound_to_exact_project(self):
        p, _, s, t=fixture(1)
        with self.assertRaisesRegex(ValueError,"approved source"):
            self.accept(dict(t,approval_ref=f"decision-service:{uid(11)}:approval:{t['approval_request_id']}"),s,p)
        with self.assertRaisesRegex(ValueError,"approved source"):
            self.accept(dict(t,scope=dict(t["scope"],speed_adjustments={"0":"other"})),s,p)

    def test_private_id_uses_existing_approval_service_contract(self):
        p, _, s, t = fixture(1)

        def approval(identity):
            return dict(t, approval_request_id=identity,
                        approval_ref=f"decision-service:{s['project_id']}:approval:{identity}")

        for identity in ("CLOU-122-P003-v1-Ryan-split", "R:" + "x" * 198):
            self.accept(approval(identity), s, p)
        for identity in ("R:" + "x" * 199, "A/b", "空格"):
            with self.subTest(identity=identity), self.assertRaisesRegex(ValueError, "approved source"):
                self.accept(approval(identity),s,p)

    def test_later_versions_share_one_binding_and_atomic_source_limit(self):
        first = deepcopy(self.ticket)
        def alternative(reg, version, source=None, kind=None):
            s=dict(self.site,registration_id=reg)
            t=dict(first,registration_id=reg,artifact_version=version)
            if source is not None:
                t["source_registration_id"]=source
            if kind is not None:
                t["ticket_kind"]=kind
                t["scope"]=dict(t["scope"])
                del t["scope"]["speed_adjustments"]
                t.update(approval_request_id=uid(33),
                         approval_ref=f'decision-service:{t["project_id"]}:approval:{uid(33)}')
            t["grant_id"]=managed.source_grant(t,s["slot_id"])
            return s,t
        self.accept()
        policy=deepcopy(self.policy)
        policy[managed.CONTROL_KEY]["bindings"][0]["voices"]["managed_private_retake"]=self.ticket["scope"]["voice_reference"]
        s2,t2=alternative(uid(1243),"fixture-v2",kind="managed_private_retake")
        self.accept(t2,s2,policy)
        self.assertEqual(first["grant_id"],t2["grant_id"])
        s3,t3=alternative(uid(1244),"fixture-v3",source=s2["registration_id"])
        self.accept(t3,s3)
        self.assertNotEqual(t2["grant_id"],t3["grant_id"])
        now=datetime.now(timezone.utc)
        def claim(path, site, ticket):
            execution=dict(site,run_id=uid(66),comment_id=uid(67))
            wnd=dict(window_id=uid(2),status="open",run_id=uid(66),
                     not_before=(now-timedelta(seconds=10)).isoformat(), expires_at=(now+timedelta(minutes=10)).isoformat())
            slots=SpeedSlots(path,lambda _:dict(ticket,window=wnd))
            try:
                result=slots.claim(site["registration_id"],site["slot_id"],execution=execution)
            except ValueError:
                return "rejected"
            return result["status"]
        with TemporaryDirectory() as p, ThreadPoolExecutor(2) as pool:
            path=Path(p)/"slots.sqlite3"
            a=pool.submit(claim,path,self.site,first)
            b=pool.submit(claim,path,s2,t2)
            self.assertCountEqual([a.result(),b.result()],["claimed","rejected"])
            self.assertEqual(claim(path,s3,t3),"claimed")

    @unittest.skipUnless(LIVE_WIN, "requires the existing Windows cast workspace")
    def test_real_local_dylan_and_ryan_request_construction_ends_before_any_claim(self):
        supervisor = importlib.import_module("audio_speed_supervisor").Supervisor
        raw = json.loads((LIVE_WIN/"audio-speed-bridge/audio-speed-bridge.json").read_bytes())
        for index, expected in ((0,("CLOU125-XU-ELDER","Dylan",990004)),(1,("C139","Ryan",960901))):
            for kind in sorted(managed.KINDS):
                with self.subTest(index=index, kind=kind):
                    policy, _, site, ticket = fixture(index, kind=kind)
                    policy={**raw,**policy}
                    worker=supervisor(policy,site)
                    self.assertIsNone(worker.slots.lookup_execution(site))
                    self.assertFalse(worker.directory.exists())
                    profile=worker.profile()
                    ticket["window"]={"isolated":True}
                    request=slot_request(ticket,site["registration_id"],site["slot_id"])
                    record={**request,"ticket":ticket,"action_key":action_key(site),"execution":{"comment_id":uid(19)}}
                    ctx, serial=worker.job_context(profile,record)
                    model=serial.base.request_binding(ctx,site["slot_id"],worker.directory)
                    self.assertEqual((model["character_id"],model["preset"],model["seed"]),expected)
                    self.assertEqual(model["spoken_text"],ticket["scope"]["line_text"])
                    self.assertEqual(model["instruct"],ticket["adjustments"]["0"])
                    self.assertEqual(model["max_generation_calls"],1)
                    self.assertIsNone(worker.slots.lookup_execution(site))
                    self.assertFalse(worker.directory.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
