"""Read-only managed tickets from frozen Fanren registrations."""
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from cover_outcome import AudioApprovalError, Pilot, ReadOnlyProjectRules, Site, audio_scope, stable_id


def uid(n):
    return str(UUID(int=n))


WORKSPACE, PROJECT, ISSUE, PARENT, OWNER, REVIEWER, PRIOR, REG, NEXT, APPROVAL, OLD_APPROVAL, PREPARE, ADOPTION, EXECUTION = (
    uid(n) for n in range(1, 15)
)
ACTIVATION = "2026-12-11T05:30:00Z"
FROZEN = "2026-12-11T05:30:01Z"
PERFORMED = "2026-12-11T05:20:00Z"
ADOPTED = "2026-12-11T05:30:02Z"
SHA = "a" * 64
SLOT = "T028_000_002"


def ref(identifier):
    return f"multica:tencent:{ISSUE}:comment:{identifier}"


def data(version, predecessor, speed=False):
    facts = dict(episode_id="11-10", segment_id="P028", line_text="原词", voice_reference="Dylan/990004",
                 transcript_revision="v2", transcript_sha256="b" * 64, defect_ref=ref(EXECUTION),
                 action_authorization_ref=ref(APPROVAL), segments=["原词"], max_generation_per_segment=1,
                 defect_confirmed=True, action_authorized=True, scope_verified=True, retake_instruction="短停顿",
                 required_checks=["target_defect"], preservation_checks=["transcript", "voice"])
    if speed:
        facts.update(speed_adjustments={"0": facts["retake_instruction"]},
                     speed_standard={"slots": [{"slot_id": SLOT}]})
    return dict(workspace_id=WORKSPACE, project_id=PROJECT, task_id=ISSUE, unit_id="11-10:P028",
                question_key=version, target_version=version, prior_registration_id=predecessor,
                question="优化同槽？", goal_scope="原槽", success_criteria="可听且语速达标", acceptance_node="独审",
                owner_ref=f"agent:{OWNER}", native_ref=ref(PREPARE), observed_at=ACTIVATION, evidence_ready_at=ACTIVATION,
                scene="audio.targeted-rework", unit_id_source="adapter", evidence_refs=[ref(EXECUTION)],
                origin=dict(instance_id="tencent", workspace_id=WORKSPACE, project_id=PROJECT,
                            issue_id=ISSUE, parent_comment_id=PARENT),
                facts=facts, choices=[dict(candidate_id="retake-segment", description="仅本槽复录", parameters={})])


def preparation(proof):
    return dict(comment_id=PREPARE, comment_revision=1, producer_id=OWNER, reviewer_id=REVIEWER,
                audio_authorization=proof)


class ManagedTicketsTest(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.checkpoint = Path(temp.name) / "checkpoint.sqlite"
        self.bridge = Path(temp.name) / ".config/decision-service/fanren-cover/audio-speed-bridge"
        self.bridge.mkdir(parents=True)
        self.profile = dict(issue_id=ISSUE, unit_id="11-10:P028", slot_id=SLOT, profile="project_cast",
                            transcript_revision="v2", transcript_sha256="b" * 64,
                            line_sha256=sha256("原词".encode()).hexdigest(),
                            voices={"managed_speed_renewal": "Dylan/990004", "managed_private_retake": "Dylan/990004"},
                            excluded_registrations=[], excluded_versions=[])
        self.bridge_policy = dict(workspace_id=WORKSPACE, project_id=PROJECT, owner_id=OWNER,
                                  audio_managed_profiles={"enabled_at": ACTIVATION, "bindings": [self.profile]})
        self.write_catalog()
        installed = Path(__file__).resolve().parents[2] / "common/audio_managed_profiles.py"
        (self.bridge / installed.name).write_bytes(installed.read_bytes())
        catalog = patch("cover_outcome.MANAGED_AUDIO_BRIDGE_DIR", self.bridge)
        catalog.start()
        self.addCleanup(catalog.stop)
        self.pilot = object.__new__(Pilot)
        self.pilot.root = f"/v2/projects/{PROJECT}"
        self.pilot.policy = dict(workspace_id=WORKSPACE, project_id=PROJECT, instance_id="tencent", lead_id=OWNER,
                                 audio_speed_renewal={"execution_ticket_source": {
                                     "registration_id": uid(19), "artifact_sha256": "d" * 64, "slot_ids": [SLOT]}})
        self.snapshots = {}
        self.targets = {}
        self.applications = {}
        self.live = {}
        self.revoke = False
        self.pilot.rules = object.__new__(ReadOnlyProjectRules)
        self.pilot.rules.checkpoint = self.checkpoint
        self.pilot.rules.load_site = lambda _, key: (Site.model_validate(self.snapshots[key]), {"route": "v2"})
        self.pilot.client = httpx.Client(base_url="https://fixture.invalid", transport=httpx.MockTransport(self.get))
        self.addCleanup(self.pilot.client.close)
        self.pilot.thread = self.thread
        with sqlite3.connect(self.checkpoint) as conn:
            conn.executescript(
                "CREATE TABLE fanren_outcome_units(id TEXT PRIMARY KEY,prepare TEXT,selected TEXT,snapshot TEXT);"
                "CREATE TABLE fanren_audio_authorization_uses(origin_ref TEXT PRIMARY KEY,registration_id TEXT UNIQUE);"
                "CREATE TABLE fanren_outcome_outbox(id TEXT,operation TEXT,revision INTEGER,body TEXT,receipt TEXT);"
                "CREATE TABLE outbox(site_id TEXT,operation TEXT,revision INTEGER,body TEXT,receipt TEXT);")
        self.previous = data("v2-P028-prior", None)
        self.proof_prior = self.private_proof(OLD_APPROVAL)
        self.put(PRIOR, self.previous, self.proof_prior, executed=True)
        self.speed = data("v2-P028-next", PRIOR, speed=True)
        self.private = data("v2-P028-next", PRIOR)
        self.speed_proof = {"role": "speed_renewal", "authority_key": uid(20), "origin": {"ref": ref(EXECUTION)},
                            "poster": {"ref": ref(APPROVAL)}, "scope": {"segments": ["原词"]}, "renewal": {
                                "source_registration_id": PRIOR, "artifact_sha256": SHA, "slot_ids": [SLOT],
                                "indexes": [0], "adjustments": {"0": "短停顿"}, "reuse": {}}}
        self.private_approved = self.private_proof(APPROVAL)

    def write_catalog(self):
        (self.bridge / "audio-speed-bridge.json").write_text(json.dumps(self.bridge_policy))

    def private_proof(self, identifier):
        return {"role": "private_approval", "origin": {"request_id": identifier,
                "ref": f"decision-service:{PROJECT}:approval:{identifier}"}, "scope": {**audio_scope(data("tmp", None)["facts"]), "artifact_version": "v2-P028-next"}}

    def thread(self, site):
        registration = next((key for key, row in self.snapshots.items() if row["target_version"] == site.target_version), REG)
        receipt = {
            "adoption": (dict(registration_id=registration, registration_revision=2, artifact_version=site.target_version,
                              candidate_id="retake-segment"), ADOPTED),
            "execution": (dict(artifact_version=site.target_version, adoption_comment_id=ADOPTION,
                               audio_scope=audio_scope(site.facts), evidence_refs=[f"sha256:{SHA}"]), PERFORMED),
        }

        def check(scope, occurred, *, frozen):
            if self.revoke:
                raise AudioApprovalError("revoked", "approval was revoked")
            return frozen

        return SimpleNamespace(receipt=lambda ident, kind, actor: receipt[kind],
                               matching=lambda kind, ident: [(ADOPTION if kind == "adoption" else EXECUTION, receipt[kind][0])],
                               reference=ref, check_audio_authorization=check)

    def get(self, request):
        self.assertEqual(request.method, "GET")
        key = request.url.path.split("/")[-2]
        return httpx.Response(200, json={"target": self.targets[key], "status": self.live[key]})

    def put(self, identifier, snapshot, proof, *, frozen_at=FROZEN, executed=False, reserve=True):
        self.snapshots[identifier] = snapshot
        self.targets[identifier] = target = dict(registration_id=identifier, project_id=PROJECT, registration_revision=2,
                                                 artifact_version=snapshot["target_version"], frozen_at=frozen_at)
        self.live[identifier] = "pending"
        application = dict(effective_candidate_id="retake-segment", artifact_version=snapshot["target_version"],
                           evidence_refs=[ref(ADOPTION)], observed_at=("2026-12-11T05:18:00Z" if executed else ADOPTED))
        applied = dict(registration_id=identifier, artifact_version=snapshot["target_version"], revision=4,
                       application=application, first_effective_action=dict(
                           evidence_refs=[ref(EXECUTION)], occurred_at=PERFORMED) if executed else None)
        with sqlite3.connect(self.checkpoint) as conn:
            conn.execute("INSERT OR REPLACE INTO fanren_outcome_units VALUES (?, ?, NULL, ?)",
                         (identifier, json.dumps(preparation(proof)), json.dumps(snapshot)))
            conn.execute("DELETE FROM fanren_audio_authorization_uses WHERE registration_id=?", (identifier,))
            if reserve:
                conn.execute("INSERT INTO fanren_audio_authorization_uses VALUES(?,?)",
                             (proof.get("authority_key", proof["origin"]["ref"]), identifier))
            conn.execute("DELETE FROM fanren_outcome_outbox WHERE id=?", (identifier,))
            conn.execute("INSERT INTO fanren_outcome_outbox VALUES (?, 'target', 1, '{}', ?)",
                         (identifier, json.dumps({"target": target})))
            conn.execute("DELETE FROM outbox WHERE site_id=?", (identifier,))
            conn.execute("INSERT INTO outbox VALUES (?, 'registration', 4, ?, ?)",
                         (identifier, json.dumps(applied), json.dumps({"registration_id": identifier, "revision": 4})))

    def expected_grant(self):
        return stable_id("fanren-managed-source-slot", [WORKSPACE, PROJECT, ISSUE, "11-10:P028", PRIOR, SHA, SLOT])

    def test_speed_renewal_managed_ticket_uses_frozen_predecessor_and_is_read_only(self):
        self.put(REG, self.speed, self.speed_proof)
        before = self.checkpoint.read_bytes()
        with patch("cover_outcome.speed_authorization", return_value=self.speed_proof) as recheck:
            ticket = self.pilot.speed_ticket(REG)
            self.assertEqual(ticket, self.pilot.speed_ticket(REG))
        self.assertEqual((ticket["ticket_kind"], ticket["grant_id"], ticket["frozen_at"]),
                         ("managed_speed_renewal", self.expected_grant(), FROZEN))
        self.assertEqual((ticket["source_registration_id"], ticket["artifact_sha256"], ticket["slot_ids"]), (PRIOR, SHA, [SLOT]))
        self.assertEqual(recheck.call_count, 2)
        self.assertEqual(self.checkpoint.read_bytes(), before)

    def test_private_new_approval_does_not_need_a_predecessor_independent_observation(self):
        self.put(REG, self.private, self.private_approved)
        ticket = self.pilot.speed_ticket(REG)
        self.assertEqual((ticket["ticket_kind"], ticket["grant_id"], ticket["approval_request_id"], ticket["artifact_sha256"]),
                         ("managed_private_retake", self.expected_grant(), APPROVAL, SHA))
        self.assertEqual(ticket["approval_ref"], self.private_approved["origin"]["ref"])
        self.revoke = True
        with self.assertRaisesRegex(AudioApprovalError, "revoked"):
            self.pilot.speed_ticket(REG)

    def test_cutover_is_strict_old_exact_paths_keep_old_ticket(self):
        self.put(REG, self.private, self.private_approved, frozen_at=ACTIVATION)
        self.assertIsNone(self.pilot.speed_ticket(REG))
        self.bridge_policy["audio_managed_profiles"]["enabled_at"] = None
        self.write_catalog()
        self.put(REG, self.private, self.private_approved)
        self.assertIsNone(self.pilot.speed_ticket(REG))
        self.bridge_policy["audio_managed_profiles"]["enabled_at"] = ACTIVATION
        self.write_catalog()
        self.pilot.policy["audio_private_approval"] = {"execution_issues": [ISSUE]}
        self.assertEqual(self.pilot.speed_ticket(REG)["ticket_kind"], "private_retake")

    def test_competing_successor_missing_reservation_and_already_executed(self):
        self.put(REG, self.private, self.private_approved, reserve=False)
        self.assertIsNone(self.pilot.speed_ticket(REG))
        self.put(REG, self.private, self.private_approved, executed=True)
        self.assertIsNone(self.pilot.speed_ticket(REG))
        self.put(REG, self.private, self.private_approved)
        self.put(NEXT, data("v2-P028-competing", PRIOR), self.private_proof(uid(21)))
        self.assertIsNone(self.pilot.speed_ticket(REG))

    def test_preflight_reuses_original_private_proof_and_reports_scope(self):
        raw = {"snapshot": self.private, "prepare_comment_id": PREPARE}
        with patch.object(self.pilot, "prepare", return_value=(Site.model_validate(self.private),
                                                                preparation(self.private_approved))):
            result = self.pilot.audio_approval_check(raw)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(result["managed_ticket"]["ticket_kind"], "managed_private_retake")
        self.assertEqual(result["managed_ticket"]["slot_ids"], [SLOT])

    def test_next_versions_use_one_configuration_and_different_predecessor_keys(self):
        first = dict(self.speed_proof)
        self.put(REG, self.speed, first)
        with patch("cover_outcome.speed_authorization", return_value=first):
            ticket1 = self.pilot.speed_ticket(REG)
        self.put(REG, self.speed, first, executed=True)
        after = data("v2-P028-third", REG, speed=True)
        second = {**first, "authority_key": uid(22), "renewal": {
            **first["renewal"], "source_registration_id": REG, "artifact_sha256": "c" * 64,
            "historical_standard_ref": ref(PREPARE)}}
        self.put(NEXT, after, second)
        with patch("cover_outcome.speed_authorization", return_value=second):
            ticket2 = self.pilot.speed_ticket(NEXT)
            self.assertIsNone(self.pilot.speed_ticket(REG))
        self.assertEqual(ticket1["grant_id"], self.expected_grant())
        self.assertEqual(ticket2["grant_id"], stable_id("fanren-managed-source-slot",
                         [WORKSPACE, PROJECT, ISSUE, "11-10:P028", REG, "c" * 64, SLOT]))
        self.assertNotIn("historical_standard_ref", ticket2)
        self.assertEqual(self.bridge_policy["audio_managed_profiles"]["enabled_at"], ACTIVATION)
        self.assertEqual(len(self.bridge_policy["audio_managed_profiles"]["bindings"]), 1)

    def test_speed_rejects_invalid_slots_and_wrong_reservation(self):
        for change in ({"slot_ids": ["T028_000_009"]}, {"indexes": [False]}, {"reuse": {"0": SHA}},
                       {"source_registration_id": uid(21)}):
            with self.subTest(change=change):
                proof = {**self.speed_proof, "renewal": {**self.speed_proof["renewal"], **change}}
                self.put(REG, self.speed, proof)
                self.assertIsNone(self.pilot.speed_ticket(REG))
        self.put(REG, self.speed, self.speed_proof, reserve=False)
        self.assertIsNone(self.pilot.speed_ticket(REG))

    def test_private_rejects_changed_voice_unexecuted_predecessor_and_current_version(self):
        other_voice = {**self.private, "facts": {**self.private["facts"], "voice_reference": "other voice"}}
        self.put(REG, other_voice, self.private_approved)
        self.assertIsNone(self.pilot.speed_ticket(REG))
        self.put(REG, self.private, self.private_approved)
        self.put(PRIOR, self.previous, self.proof_prior)
        self.assertIsNone(self.pilot.speed_ticket(REG))
        self.put(PRIOR, self.previous, self.proof_prior, executed=True)
        self.targets[REG]["artifact_version"] = "wrong-active-version"
        with self.assertRaisesRegex(ValueError, "adopted artifact version"):
            self.pilot.speed_ticket(REG)

    def test_speed_preflight_without_a_registered_target(self):
        raw = {"snapshot": self.speed, "prepare_comment_id": PREPARE}
        with patch.object(self.pilot, "prepare", return_value=(Site.model_validate(self.speed),
                                                                preparation(self.speed_proof))):
            report = self.pilot.audio_approval_check(raw)
        self.assertEqual(report["managed_ticket"], {
            "status": "eligible_before_registration", "ticket_kind": "managed_speed_renewal",
            "slot_ids": [SLOT], "source_registration_id": PRIOR, "enabled_at": ACTIVATION,
        })

    def test_missing_disabled_wrong_voice_and_excluded_profile_rejects_ticket(self):
        self.put(REG, self.private, self.private_approved)
        mutations = (
            {"enabled_at": None, "bindings": [self.profile]},
            {"enabled_at": ACTIVATION, "bindings": []},
            {"enabled_at": ACTIVATION, "bindings": [{**self.profile, "voices": {"managed_private_retake": "wrong"}}]},
            {"enabled_at": ACTIVATION, "bindings": [{**self.profile, "excluded_versions": [self.private["target_version"]]}]},
            {"enabled_at": ACTIVATION, "bindings": [{**self.profile, "excluded_registrations": [REG]}]},
        )
        for case in mutations:
            with self.subTest(case=case):
                self.bridge_policy["audio_managed_profiles"] = case
                self.write_catalog()
                self.assertIsNone(self.pilot.speed_ticket(REG))
        (self.bridge / "audio-speed-bridge.json").unlink()
        self.assertIsNone(self.pilot.speed_ticket(REG))

    def test_preflight_cannot_report_managed_eligibility_for_unavailable_profile(self):
        raw = {"snapshot": self.private, "prepare_comment_id": PREPARE, "managed_ticket": True}
        fixture = (Site.model_validate(self.private), preparation(self.private_approved))
        self.profile["voices"]["managed_private_retake"] = "wrong"
        self.write_catalog()
        with patch.object(self.pilot, "prepare", return_value=fixture):
            report = self.pilot.audio_approval_check(raw)
            self.assertEqual((report["managed_ticket"]["status"], report["managed_ticket"]["reason_code"]),
                             ("not_eligible", "managed_profile"))
            self.bridge_policy["audio_managed_profiles"]["enabled_at"] = None
            self.write_catalog()
            report = self.pilot.audio_approval_check(raw)
            self.assertEqual((report["managed_ticket"]["status"], report["managed_ticket"]["reason_code"]),
                             ("not_eligible", "managed_closed"))

    def test_supplied_home_cannot_redirect_trusted_catalog(self):
        with patch.dict("os.environ", {"HOME": str(self.checkpoint.parent)}), patch(
                "cover_outcome.MANAGED_AUDIO_BRIDGE_DIR", self.bridge / "unavailable"):
            self.assertIsNone(self.pilot._managed_audio_catalog())

    def test_standing_speed_needs_one_frozen_tuning_without_duplicate_retake_hint(self):
        original = {key: value for key, value in self.speed["facts"].items() if key != "retake_instruction"}
        self.put(REG, {**self.speed, "facts": original}, self.speed_proof)
        with patch("cover_outcome.speed_authorization", return_value=self.speed_proof):
            ticket = self.pilot.speed_ticket(REG)
        self.assertEqual(ticket["adjustments"], {"0": "短停顿"})
        self.assertNotIn("retake_instruction", ticket["scope"])

    def test_private_ticket_keeps_an_exact_original_named_or_maximum_length_request_id(self):
        for approval in ("CLOU-122_P003:v1-Ryan.split", "P" + "-x" * 99 + "A"):
            with self.subTest(approval=approval):
                proof = self.private_proof(approval)
                self.put(REG, self.private, proof)
                ticket = self.pilot.speed_ticket(REG)
                self.assertEqual(ticket["approval_request_id"], approval)
                self.assertEqual(ticket["approval_ref"], f"decision-service:{PROJECT}:approval:{approval}")
                self.assertEqual(ticket["grant_id"], self.expected_grant())

    def test_private_ticket_refuses_mismatched_or_invalid_original_request_id(self):
        for approval in ("INVALID/slash", "-BAD-FIRST", "A" * 201):
            with self.subTest(approval=approval):
                self.put(REG, self.private, self.private_proof(approval))
                self.assertIsNone(self.pilot.speed_ticket(REG))
        wrong = self.private_proof("VALID-ID")
        wrong["origin"]["ref"] = f"decision-service:{PROJECT}:approval:DIFFERENT-ID"
        self.put(REG, self.private, wrong)
        self.assertIsNone(self.pilot.speed_ticket(REG))
