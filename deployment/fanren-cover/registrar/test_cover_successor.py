"""Isolated cover revisions through the deployed registrar's normal Pilot methods."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext, redirect_stdout
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch
from uuid import UUID

import httpx
from cover_outcome import MARKER, NativeThread, Pilot, Site, stable_id


def uid(n):
    return str(UUID(int=n))


WORK, PROJECT, ISSUE, ROOT, OWNER, PRODUCER, REVIEWER = map(uid, range(1, 8))
ENABLED = "2026-12-02T07:35:50Z"


def stamp(index):
    return f"2026-12-11T09:00:{index:02d}Z"


def ref(comment):
    return f"multica:tencent:{ISSUE}:comment:{comment}"


class CoverSuccessorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        rules = self.directory / "rules"
        rules.mkdir()
        (rules / "cover.internal_review.json").write_text(json.dumps({
            "scene": "cover.internal_review",
            "required": [{"id": "export", "field": "original_version", "equals_field": "target_version"}],
        }))
        subprocess.run(["git", "init", "--quiet", "-b", "main", str(self.directory)], check=True)
        subprocess.run(["git", "-C", str(self.directory), "add", "rules"], check=True)
        subprocess.run(["git", "-C", str(self.directory), "-c", "user.name=Fixture",
                        "-c", "user.email=fixture@example.invalid", "commit", "-qm", "fixture"], check=True)
        self.config = {"bindings": [{"workspace_id": WORK, "project_id": PROJECT,
                       "scene": "cover.internal_review", "repository": str(self.directory),
                       "ref": "refs/heads/main", "directory": "rules",
                       "enabled_at": ENABLED, "multica_instance_id": "tencent", "route_version": "fixture"}]}
        self.policy = {"workspace_id": WORK, "project_id": PROJECT, "instance_id": "tencent", "lead_id": OWNER,
                       "scene_enabled_at": {"cover.internal_review": ENABLED, "audio.targeted-rework": ENABLED}}
        self.comments = {}
        self.registrations = {}
        self.targets = {}
        self.observations = {}
        self.lost = None
        self.client = httpx.Client(base_url="https://receipt.invalid", transport=httpx.MockTransport(self.respond))
        self.addCleanup(self.client.close)
        self.pilot = self.reopen()
        native = patch.dict(os.environ, MULTICA_CLI_PATH="/fixture/multica", MULTICA_TOKEN="synthetic",
                            DECISION_OUTCOME_REPORT_ATTESTATION_KEY="a-test-attestation-value-is-never-read")
        self.addCleanup(native.stop)
        native.start()
        os.environ.pop("DECISION_OUTCOME_REPORT_ATTESTATION_KEY")
        query = patch.object(NativeThread, "query", staticmethod(self.query))
        self.addCleanup(query.stop)
        query.start()
        self.native(ROOT, OWNER, 0)

    def reopen(self):
        return Pilot(self.config, self.directory / "checkpoint.sqlite", self.policy, self.client)

    def query(self, command):
        if "get" in command:
            return {"id": command[-1], "project_id": PROJECT, "workspace_id": WORK}
        self.assertEqual(command[-3], "--thread")
        return list(self.comments.values())

    def respond(self, req):
        path = req.url.path
        if req.method == "GET" and path.endswith("/decision-outcomes"):
            return httpx.Response(200, json={"items": [], "next_cursor": None})
        if req.method == "GET" and not path.rstrip("/").endswith("/registrations"):
            identifier = path.split("/")[-1]
            revision = int(req.url.params["revision"])
            return httpx.Response(200, json=self.registrations[identifier, revision])
        self.assertEqual(req.method, "POST")
        body = json.loads(req.content)
        if path.endswith("/registrations"):
            item = dict(body, project_id=PROJECT)
            self.registrations[body["registration_id"], body["revision"]] = item
            return httpx.Response(200, json={"registration": item})
        identifier = path.split("/")[-3]
        if path.endswith("/outcome/target"):
            registration = self.registrations[identifier, body["registration_revision"]]
            item = dict(project_id=PROJECT, registration_id=identifier, frozen_at=stamp(22),
                        scene_id=registration["scene_id"], artifact_version=registration["artifact_version"],
                        registration_revision=body["registration_revision"], sample_kind="natural")
            duplicate = identifier in self.targets
            self.assertEqual(self.targets.setdefault(identifier, item), item)
            if self.lost == identifier:
                self.lost = None
                raise httpx.ReadTimeout("fixture lost committed response", request=req)
            return httpx.Response(200, json={"target": item, "duplicate": duplicate})
        self.assertTrue(path.endswith("/outcome/observations"), path)
        item = dict(body, project_id=PROJECT, registration_id=identifier)
        key = identifier, body["revision"]
        duplicate = key in self.observations
        self.assertEqual(self.observations.setdefault(key, item), item)
        return httpx.Response(200, json={"observation": item, "duplicate": duplicate})

    def native(self, comment, actor, index, *, parent=ROOT, **fields):
        self.comments[comment] = dict(id=comment, parent_id=parent, issue_id=ISSUE, author_id=actor,
                                      author_type="agent", created_at=stamp(index), revision=1,
                                      content=f"{MARKER}\n" + json.dumps(fields))
        return comment

    def scope(self, version, clock, prior=None, **changes):
        initial = dict(workspace_id=WORK, project_id=PROJECT, task_id=ISSUE, unit_id="cover-pilot",
                       scene="cover.internal_review", unit_id_source="native", question_key=version, question="revise",
                       target_version=version, goal_scope="approved cover", success_criteria="same version reviewed",
                       acceptance_node="approved-for-assembly", owner_ref=f"agent:{OWNER}",
                       native_ref=ref(ROOT), observed_at=stamp(clock), evidence_ready_at=stamp(clock),
                       facts={"original_version": version}, evidence_refs=[ref(ROOT)],
                       choices=[{"candidate_id": "revise", "description": "Revise in the approved scope", "parameters": {}}],
                       origin=dict(instance_id="tencent", workspace_id=WORK, project_id=PROJECT, issue_id=ISSUE,
                                   parent_comment_id=ROOT), prior_registration_id=prior)
        initial.update(changes)
        return initial

    def prepare(self, source, clock, **fields):
        preparation = dict(kind="prepare", unit_id=source["unit_id"], artifact_version=source["target_version"],
                           goal_scope=source["goal_scope"], criterion=source["success_criteria"],
                           acceptance_node=source["acceptance_node"], producer_id=PRODUCER, reviewer_id=REVIEWER,
                           execution_started=False)
        preparation.update(fields)
        key = self.native(uid(100 + len(self.comments)), OWNER, clock, **preparation)
        return {"snapshot": source, "prepare_comment_id": key}

    def register_first(self):
        return self.pilot.register(self.prepare(self.scope("r1", 12), 11))["registration"]["registration_id"]

    def test_two_successors_replay_same_input_and_lost_target_ack(self):
        prior = self.register_first()
        request = self.prepare(self.scope("r2", 14, prior), 13)
        expected = stable_id("registration", Site.model_validate(request["snapshot"]).identity())
        self.assertEqual(self.pilot.business_input(request["snapshot"])["prepare_comment_id"],
                         request["prepare_comment_id"])
        self.lost = expected
        with self.assertRaisesRegex(httpx.ReadTimeout, "lost committed"):
            self.pilot.register(request)
        self.pilot = self.reopen()
        recovered = self.pilot.register(request)
        self.assertEqual(recovered["registration"]["registration_id"], expected)
        self.assertEqual(recovered["target_receipt"]["duplicate"], True)
        self.assertEqual(self.pilot.register(request), recovered)
        self.assertEqual(self.registrations[expected, 1]["previous_registration_id"], prior)
        newest = self.pilot.register(self.prepare(self.scope("r3", 16, expected), 15))
        self.assertEqual(self.registrations[newest["registration"]["registration_id"], 1]["previous_registration_id"], expected)
        self.assertEqual(len(self.targets), 3)
        self.assertEqual(len(self.pilot.rules.pending()), 0)
        changed = deepcopy(request)
        changed["snapshot"]["facts"]["new_fact"] = False
        with self.assertRaisesRegex(ValueError, "different input"):
            self.pilot.register(changed)

    def test_regular_register_cli_uses_managed_predecessor(self):
        from cover_decision import main
        old = self.register_first()
        raw = self.prepare(self.scope("r2", 14, old), 13)["snapshot"]
        config_path = self.directory / "config.json"
        policy_path = self.directory / "policy.json"
        config_path.write_text(json.dumps(self.config))
        policy_path.write_text(json.dumps(self.policy))
        args = ["cover_decision.py", "--config", str(config_path), "--checkpoint",
                str(self.directory / "checkpoint.sqlite"), "--pilot-config", str(policy_path), "register"]
        output = io.StringIO()
        with patch.object(sys, "argv", args), patch.object(sys, "stdin", io.StringIO(json.dumps(raw))), \
                patch("cover_outcome.project_client", return_value=nullcontext(self.client)), redirect_stdout(output):
            self.assertEqual(main(), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(self.registrations[result["registration_id"], 1]["previous_registration_id"], old)
        self.assertEqual(result["direct_outcome"]["target"]["artifact_version"], "r2")

    def test_in_scope_roles_new_version_and_one_successor(self):
        prior = self.register_first()
        for requested, detail in [
            (self.scope("r2", 14, prior, goal_scope="different goal"), "same source"),
            (self.scope("r2", 14, prior, success_criteria="different criteria"), "same source"),
            (self.scope("r2", 14, prior, acceptance_node="different node"), "same source"),
            (self.scope("r2", 14, prior, unit_id="alien"), "same source"),
            (self.scope("r1", 14, prior, question_key="new question"), "same source"),
            (self.scope("r2", 14, prior, origin=dict(self.scope("r1", 12)["origin"], parent_comment_id=uid(8))),
             "same source"),
            (self.scope("r2", 14, prior, sample_kind="exercise"), "fresh natural"),
        ]:
            with self.subTest(detail=detail, requested=requested), self.assertRaisesRegex(ValueError, detail):
                self.pilot.register(self.prepare(requested, 13))
        with self.assertRaisesRegex(ValueError, "independent"):
            self.pilot.register(self.prepare(self.scope("r2", 14, prior), 13, reviewer_id=PRODUCER))
        request = self.prepare(self.scope("r2", 16, prior), 15)
        with self.assertRaisesRegex(ValueError, "exactly one|more than one"):
            self.pilot.business_input(request["snapshot"])
        self.pilot.register(request)
        with self.assertRaisesRegex(ValueError, "already has a successor"):
            self.pilot.register(self.prepare(self.scope("other", 18, prior), 17))
        self.assertEqual(len(self.targets), 2)

    def test_prior_ordinary_row_stays_on_legacy_route(self):
        prior = self.pilot.rules.register(self.scope("r1", 12))["registration_id"]
        snapshot = self.scope("r2", 14, prior)
        self.assertIsNone(self.pilot.business_input(snapshot))
        with self.assertRaisesRegex(ValueError, "confirmed pilot"):
            self.pilot.register(self.prepare(snapshot, 13))
        self.assertEqual(self.targets, {})

    def test_known_pilot_successor_with_missing_prepare_cannot_fall_through(self):
        prior = self.register_first()
        with self.assertRaisesRegex(ValueError, "preparation"):
            self.pilot.business_input(self.scope("r2", 14, prior))
        self.assertEqual(len(self.targets), 1)

    def test_original_receipt_and_independent_preparation_required(self):
        first = self.prepare(self.scope("r1", 12), 11)
        prior = stable_id("registration", Site.model_validate(first["snapshot"]).identity())
        self.lost = prior
        with self.assertRaises(httpx.ReadTimeout):
            self.pilot.register(first)
        request = self.prepare(self.scope("r2", 14, prior), 13)
        with self.assertRaisesRegex(ValueError, "confirmed pilot"):
            self.pilot.register(request)
        self.pilot.register(first)
        self.comments[request["prepare_comment_id"]]["revision"] = 2
        with self.assertRaisesRegex(ValueError, "edited"):
            self.pilot.register(request)
        self.assertEqual(set(self.targets), {prior})

    def test_competing_successors_can_freeze_only_one(self):
        prior = self.register_first()
        requests = [self.prepare(self.scope(name, 14, prior), 13) for name in ["r2", "r2-alt"]]
        barrier = Barrier(2)

        def attempt(raw):
            pilot = self.reopen()
            recall = pilot.recall

            def together(raw):
                result = recall(raw)
                barrier.wait(timeout=5)
                return result

            pilot.recall = together
            try:
                return pilot.register(raw)["registration"]["registration_id"]
            except ValueError as error:
                self.assertIn("already has a successor", str(error))
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, requests))
        self.assertEqual(len([r for r in results if r]), 1)
        self.assertEqual(len(self.targets), 2)

    def test_automatic_observe_uses_only_current_registration_and_version(self):
        previous = self.register_first()
        current = self.pilot.register(self.prepare(self.scope("r2", 15, previous), 13))["registration"]["registration_id"]
        adopted = self.native(uid(200), OWNER, 23, kind="adoption", unit_id="cover-pilot",
                              artifact_version="r2", candidate_id="revise")
        executed = self.native(uid(201), PRODUCER, 24, kind="execution", unit_id="cover-pilot", artifact_version="r2",
                               adoption_comment_id=adopted, evidence_refs=[ref(ROOT)])
        application = dict(kind="application", task_id=ISSUE, unit_id="cover-pilot", artifact_version="r2",
                           observed_at=stamp(23), selection="recommended", effective_candidate_id="revise",
                           reason="recorded selection", evidence_refs=[ref(adopted)], revision=1)
        self.pilot.rules.record(current, application)
        self.pilot.rules.record(current, dict(kind="result", task_id=ISSUE, unit_id="cover-pilot", artifact_version="r2",
                                observed_at=stamp(24), revision=1, evidence_refs=[ref(executed)],
                                goal_id="approved cover", action_ref=ref(executed), outcome="pending",
                                execution_status="completed", quality_status="pending", result_refs=[ref(executed)],
                                first_effective_action={"occurred_at": stamp(24), "evidence_refs": [ref(executed)]}))
        self.pilot.rules.flush(self.client)
        revision = self.pilot.confirmed_registration(current)["revision"]
        template = dict(kind="verification", unit_id="cover-pilot", execution_comment_id=executed,
                        registration_revision=revision, outcome="not_met", reason="title illegible",
                        evidence_refs=[ref(ROOT)])
        self.native(uid(202), REVIEWER, 25, **dict(template, artifact_version="r1", registration_id=previous))
        self.native(uid(203), REVIEWER, 26, **dict(template, artifact_version="r2", registration_id=previous))
        obsolete_execution = self.native(uid(207), PRODUCER, 23, kind="execution", unit_id="cover-pilot",
                                        artifact_version="r1", adoption_comment_id=adopted,
                                        evidence_refs=[ref(ROOT)])
        self.native(uid(204), REVIEWER, 27, **dict(template, artifact_version="r2", registration_id=current,
                                                  execution_comment_id=obsolete_execution))
        valid = self.native(uid(205), REVIEWER, 28, **dict(template, artifact_version="r2", registration_id=current))
        recovered = self.pilot.recover_outcomes(current)
        self.assertEqual(recovered["status"], "recorded")
        self.assertEqual(recovered["delivery"][0]["observation"]["verification"]["event_id"], valid)
        self.assertEqual(self.reopen().recover_outcomes(current), {"status": "recorded", "delivery": []})
        self.assertEqual(set(self.observations), {(current, 1)})


if __name__ == "__main__":
    unittest.main()
