import json
import unittest
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import install_evidence
from supplement_evidence import verify
from test_assets import image, uid


class TestSupplementEvidence(unittest.TestCase):
    def setUp(self):
        self.policy = {
            "workspace": uid(90), "project": uid(91), "lead": uid(92), "designer": uid(93),
            "reviewers": [uid(94)], "instance": "instance", "enabled_at": self.time(0),
        }
        self.lead, self.design, self.qa = uid(92), uid(93), uid(94)
        self.source = uid(100)
        self.prep = {"comment_id": uid(3), "producer_id": self.design, "reviewer_id": self.qa}
        self.comments = {}
        self.payloads = {}
        self.site = SimpleNamespace(
            scene="cover.internal_review", sample_kind="natural", workspace_id=uid(90), project_id=uid(91),
            owner_ref="agent:" + self.lead, origin=SimpleNamespace(instance_id="instance", parent_comment_id=uid(1)),
            observed_at=self.time(3), unit_id="unit", task_id=uid(89), target_version="second",
            goal_scope="goal", success_criteria="criterion", acceptance_node="node",
            evidence_refs=["comment:" + uid(2)], choices=[SimpleNamespace(candidate_id="revise")],
        )
        self.thread = SimpleNamespace(
            site=self.site, comments=self.comments, in_scope=lambda row: row.get("parent_id") != "outside",
            reference=lambda identifier: "multica:instance:" + uid(89) + ":comment:" + identifier,
            receipt=self.receipt,
        )
        self.add(1, uid(98), author_type="member")
        self.add(2, self.lead)
        self.add(3, self.lead, kind="prepare", producer_id=self.design, reviewer_id=self.qa,
                 execution_started=False, goal_scope="goal", criterion="criterion", acceptance_node="node")
        self.add(4, self.lead, kind="adoption", registration_id=self.source, candidate_id="revise")
        self.add(5, self.design)
        manifest = {}
        assets = {}
        for role, number, px in (("original", 70, 250), ("titled", 71, 160), ("masked", 72, 160)):
            digest = self.attach(5, number, "image/png", image(px, px, number))
            manifest[role] = {"id": uid(number), "sha256": digest}
            assets[role] = {"attachment_id": uid(number), "sha256": digest, "dimensions": f"{px}x{px}"}
        archive_digest = self.attach(5, 73, "application/zip", b"PK\x03\x04original-archive")
        assets["source_zip"] = {"attachment_id": uid(73), "sha256": archive_digest}
        hashes = ["sha256:" + item["sha256"] for item in manifest.values()]
        self.add(6, self.design, kind="execution", adoption_comment_id=uid(4), asset_comment_id=uid(5),
                 evidence_refs=hashes, cover_assets=manifest)
        self.add(7, self.qa)
        self.review = {
            "kind": "verification", "unit_id": "unit", "artifact_version": "second",
            "registration_id": self.source, "registration_revision": None,
            "registration_revision_reason": "the execution revision was unavailable",
            "execution_comment_id": uid(6), "asset_comment_id": uid(5),
            "outcome": "not_met", "reason": "JPEG first read missed the main subject", "independence": "independent",
            "evidence_refs": [self.thread.reference(uid(6)), *hashes], "assets": assets,
            "blind_first_read": {
                "source": uid(72) + " sha256:" + manifest["masked"]["sha256"],
                "presentation": "160x160 JPEG", "verbatim": "I see two bottles on a tray",
            },
            "checks": {
                "observed_blind_read_jpeg": {"outcome": "not_met", "reason": "tray"},
                "direct_png_blind_or_human": {"outcome": "pending", "reason": "unavailable"},
            },
        }
        self.store_review()
        self.add(8, self.lead)
        self.comments[uid(8)]["content"] = "Re-export from " + ", ".join(uid(x) for x in range(70, 74))
        self.add(9, self.lead, kind="cover_evidence", registration_id=self.source,
                 source_comment_id=uid(1), brief_comment_id=uid(2), adoption_comment_id=uid(4),
                 execution_comment_id=uid(6), verification_comment_id=uid(7), verification_attachment_id=uid(74),
                 reexport_comment_id=uid(8), source_binding_verified=True, same_source_verified=True,
                 series_reference_verified=True)

    @staticmethod
    def time(second):
        return f"2026-01-01T00:00:{second:02}Z"

    def add(self, number, author, author_type="agent", **fields):
        self.comments[uid(number)] = {
            "id": uid(number), "issue_id": uid(89), "type": "comment", "revision": 1,
            "created_at": self.time(number), "updated_at": self.time(number), "author_type": author_type,
            "author_id": author, "source_task_id": uid(132 if author == self.design else 150 + number),
            "parent_id": uid(1), "attachments": [], "content": "original native text",
            "fields": dict(unit_id="unit", artifact_version="second", **fields),
        }

    def attach(self, comment, number, media_type, data):
        row = self.comments[uid(comment)]
        self.payloads[uid(number)] = data
        row["attachments"].append({
            "id": uid(number), "comment_id": uid(comment), "issue_id": uid(89), "workspace_id": uid(90),
            "uploader_type": "agent", "uploader_id": row["author_id"], "content_type": media_type,
            "created_at": row["created_at"], "size_bytes": len(data),
        })
        return sha256(data).hexdigest()

    def store_review(self):
        self.comments[uid(7)]["attachments"].clear()
        self.attach(7, 74, "application/json", json.dumps(self.review).encode())

    def receipt(self, identifier, kind, author):
        row = self.comments[identifier]
        assert (row["fields"]["kind"], row["author_id"], row["fields"]["unit_id"]) == (kind, author, "unit")
        return row["fields"], row["created_at"]

    def supplement(self):
        return verify(self.thread, self.prep, self.source, self.policy, uid(9), self.payloads.__getitem__)

    def test_early_review_retains_outcome_and_pending_boundary(self):
        result = self.supplement()
        self.assertEqual(result["facts"], {
            "source_binding_verified": True, "original_version": "second", "sample_version": "second",
            "sample_px": 160, "same_source_verified": True, "independent_review_verified": True,
            "mandatory_checks_pass": False,
        })
        self.assertEqual(result["verification_comment_id"], uid(7))
        self.assertEqual(result["verification"], self.review)
        self.assertIsNone(result["verification"]["registration_revision"])
        self.assertEqual(result["verification"]["checks"]["direct_png_blind_or_human"]["outcome"], "pending")

    def test_edited_outside_or_foreign_source_fails(self):
        for number, field, bad in (
            (2, "parent_id", "outside"), (5, "source_task_id", uid(111)), (7, "author_id", self.design),
            (7, "revision", 2), (8, "author_id", self.qa), (9, "author_id", self.design),
        ):
            row = self.comments[uid(number)]
            prior = row[field]
            with self.subTest(number=number, field=field):
                row[field] = bad
                with self.assertRaises(ValueError):
                    self.supplement()
                row[field] = prior

    def test_claimed_online_revision_or_wrong_execution_fails(self):
        for field, bad in (("registration_revision", 2), ("execution_comment_id", uid(99)),
                           ("registration_id", uid(99)), ("outcome", "pending")):
            prior = self.review[field]
            self.review[field] = bad
            self.store_review()
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.supplement()
            self.review[field] = prior

    def test_byte_and_origin_changes_fail(self):
        old = self.payloads[uid(71)]
        self.payloads[uid(71)] = old[:-1] + bytes([old[-1] ^ 1])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.supplement()
        self.payloads[uid(71)] = old
        reexport = self.comments[uid(8)]
        links = reexport["content"]
        reexport["content"] = "another candidate"
        with self.assertRaisesRegex(ValueError, "owner re-export"):
            self.supplement()
        reexport["content"] = links
        self.comments[uid(7)]["attachments"][0]["uploader_id"] = self.lead
        with self.assertRaisesRegex(ValueError, "uploader"):
            self.supplement()

    def test_source_archive_keeps_existing_digest_failure(self):
        archive = self.payloads[uid(73)]
        self.payloads[uid(73)] = archive[:-1] + b"!"
        with self.assertRaisesRegex(ValueError, "source archive differs"):
            self.supplement()


class TestCoverEvidenceRelease(unittest.TestCase):
    def test_stage_activate_and_restore_original_without_ledger_or_rule_writes(self):
        with TemporaryDirectory() as folder, patch.object(install_evidence, "PYTHON", sys.executable):
            root = Path(folder).resolve()
            v1, v2 = "cover-evidence-v1", "cover-evidence-v2"
            originals = {
                f"{v1}/cover_evidence.py": b"invalid fixture code is never executed",
                f"{v1}/supplement_evidence.py": b"old supplement bytes",
                f"{v1}/registration.lock": b"old lock marker",
                "project_rules.py": b"host shared rule bytes",
                "source.sqlite3": b"do not open the source ledger",
                "cover-evidence": install_evidence.previous_launcher(root),
            }
            for name in ("assets.py", "cycle.py"):
                originals[f"cover/{name}"] = Path(__file__).resolve().with_name(name).read_bytes()
            for name, body in originals.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(body)
            command = root / "cover-evidence"
            command.chmod(0o700)
            baseline = {name: {install_evidence.digest(body)} for name, body in originals.items()
                        if name.startswith(v1) and name.endswith(".py")}
            dependencies = {name: {install_evidence.digest(originals[name])} for name in
                            ("cover/assets.py", "cover/cycle.py", "project_rules.py")}

            with patch.multiple(install_evidence, BASELINE=baseline, DEPENDENCIES=dependencies):
                deploy = lambda action: install_evidence.deploy(root, action)
                self.assertEqual(deploy("install")["staged"], v2)
                self.assertEqual(command.read_bytes(), originals["cover-evidence"])
                self.assertEqual(deploy("activate")["active"], v2)
                self.assertTrue(deploy("verify")["enabled"])
                self.assertEqual(deploy("activate")["active"], v2)
                self.assertFalse(deploy("stop")["enabled"])
                self.assertTrue(deploy("activate")["enabled"])
                self.assertEqual(deploy("restore-previous")["active"], v1)
                self.assertEqual(deploy("verify")["active"], v1)
                for name, body in originals.items():
                    self.assertEqual((root / name).read_bytes(), body)
                helper = root / v2 / install_evidence.COMMON
                helper.write_bytes(b"print('different')")
                with self.assertRaisesRegex(ValueError, "release drift"):
                    deploy("activate")
                self.assertEqual(command.read_bytes(), originals["cover-evidence"])
