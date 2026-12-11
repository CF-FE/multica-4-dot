"""Bind a cover evidence supplement to original native comments and files."""

import json
import re
from hashlib import sha256
from uuid import UUID

from assets import ROLES, validate_assets
from cycle import SCENE, immutable, instant, require


WITNESS_FIELDS = {
    "kind", "unit_id", "registration_id", "artifact_version", "source_comment_id",
    "brief_comment_id", "adoption_comment_id", "execution_comment_id",
    "verification_comment_id", "verification_attachment_id", "reexport_comment_id",
    "source_binding_verified", "same_source_verified", "series_reference_verified",
}


def native_id(value):
    try:
        identifier = UUID(value)
    except (AttributeError, TypeError, ValueError):
        raise ValueError("expected an original native UUID") from None
    require(identifier.int and str(identifier) == value, "expected canonical native UUID")
    return value


def original_comment(thread, identifier, author=None):
    row = thread.comments.get(native_id(identifier))
    require(
        immutable(row)
        and row.get("type") == "comment"
        and row.get("issue_id") == thread.site.task_id
        and thread.in_scope(row)
        and (
            author is None
            or (
                row.get("author_type") == "agent"
                and row.get("author_id") == author
                and native_id(row.get("source_task_id"))
            )
        ),
        "invalid original same-thread comment or author",
    )
    return row


def attachment_metadata(thread, row, identifier, media_type):
    matches = [a for a in row.get("attachments") or [] if a.get("id") == native_id(identifier)]
    require(len(matches) == 1, "attachment is missing or ambiguous")
    match = matches[0]
    require(
        (
            match.get("content_type"), match.get("comment_id"), match.get("issue_id"),
            match.get("workspace_id"), match.get("uploader_type"), match.get("uploader_id"),
        ) == (
            media_type, row["id"], thread.site.task_id, thread.site.workspace_id,
            row["author_type"], row["author_id"],
        )
        and type(match.get("size_bytes")) is int
        and match["size_bytes"] > 0
        and instant(match["created_at"]) <= instant(row["created_at"]),
        "attachment does not match its original native comment or uploader",
    )
    return match


def bytes_for(meta, read, max_size):
    require(meta["size_bytes"] <= max_size, "original attachment exceeds validation limit")
    data = read(meta["id"])
    require(isinstance(data, bytes) and len(data) == meta["size_bytes"],
            "original attachment byte length differs")
    return data


def unique_fields(pairs):
    out = dict(pairs)
    require(len(out) == len(pairs), "duplicate fields in review attachment")
    return out


def nonblank(text):
    return isinstance(text, str) and bool(text.strip())


def verify(thread, prep, source, policy, evidence_id, read):
    site = thread.site
    lead, designer, reviewer = policy["lead"], prep["producer_id"], prep["reviewer_id"]
    version = site.target_version
    require(
        site.origin is not None and (
            site.scene, site.sample_kind, site.workspace_id, site.project_id,
            site.owner_ref, site.origin.instance_id,
        ) == (SCENE, "natural", policy["workspace"], policy["project"], "agent:" + lead, policy["instance"])
        and designer == policy["designer"] and reviewer in policy["reviewers"]
        and len({lead, designer, reviewer}) == 3,
        "outside current natural cover ownership and independent review roles",
    )
    native_id(source)
    original_comment(thread, evidence_id, lead)
    witness, evidence_at = thread.receipt(evidence_id, "cover_evidence", lead)
    require(
        set(witness) == WITNESS_FIELDS
        and (witness["registration_id"], witness["artifact_version"]) == (source, version)
        and all(witness[k] is True for k in (
            "source_binding_verified", "same_source_verified", "series_reference_verified",
        )),
        "owner supplement must name the original evidence and confirm source, re-export and series",
    )
    source_id, brief_id = witness["source_comment_id"], witness["brief_comment_id"]
    require(source_id == site.origin.parent_comment_id, "source is outside the frozen original thread")
    for cid in (source_id, brief_id):
        require(
            cid == site.origin.parent_comment_id
            or f"comment:{cid}" in site.evidence_refs
            or thread.reference(cid) in site.evidence_refs,
            "source or brief is absent from the original registration",
        )
    source_row = original_comment(thread, source_id)
    brief = original_comment(thread, brief_id, lead)
    prepare_id = prep["comment_id"]
    original_comment(thread, prepare_id, lead)
    prepared, prepared_at = thread.receipt(prepare_id, "prepare", lead)
    require(
        prepared.get("execution_started") is False
        and (prepared.get("artifact_version"), prepared.get("producer_id"), prepared.get("reviewer_id"),
             prepared.get("goal_scope"), prepared.get("criterion"), prepared.get("acceptance_node"))
        == (version, designer, reviewer, site.goal_scope, site.success_criteria, site.acceptance_node),
        "original preparation did not freeze this candidate, goal and roles",
    )
    adoption_id, execution_id = witness["adoption_comment_id"], witness["execution_comment_id"]
    original_comment(thread, adoption_id, lead)
    adoption, adoption_at = thread.receipt(adoption_id, "adoption", lead)
    require(
        (adoption.get("registration_id"), adoption.get("artifact_version")) == (source, version)
        and adoption.get("candidate_id") in {choice.candidate_id for choice in site.choices}
        and adoption.get("candidate_id") != "adopt",
        "only the existing candidate execution may be recorded",
    )
    execution_row = original_comment(thread, execution_id, designer)
    execution, execution_at = thread.receipt(execution_id, "execution", designer)
    require(
        (execution.get("artifact_version"), execution.get("adoption_comment_id")) == (version, adoption_id),
        "execution is not bound to the original candidate and adoption",
    )
    asset_id = execution.get("asset_comment_id", execution_id)
    asset = original_comment(thread, asset_id, designer)
    verification_id = witness["verification_comment_id"]
    verification_row = original_comment(thread, verification_id, reviewer)
    verification_at = verification_row["created_at"]
    reexport_id = witness["reexport_comment_id"]
    reexport = original_comment(thread, reexport_id, lead)
    require(
        instant(policy["enabled_at"]) <= instant(source_row["created_at"])
        <= instant(brief["created_at"]) <= instant(prepared_at)
        <= instant(site.observed_at) < instant(adoption_at)
        <= instant(asset["created_at"]) <= instant(execution_at)
        < instant(verification_at) <= instant(evidence_at)
        and instant(asset["created_at"]) <= instant(reexport["created_at"]) <= instant(evidence_at)
        and asset["source_task_id"] == execution_row["source_task_id"]
        and nonblank(reexport["content"])
        and evidence_id not in {source_id, brief_id, prepare_id, reexport_id},
        "native evidence is not ordered or from the original execution",
    )

    verification_attachment_id = witness["verification_attachment_id"]
    meta = attachment_metadata(thread, verification_row, verification_attachment_id, "application/json")
    raw_review = bytes_for(meta, read, 128 * 1024)
    verification = json.loads(raw_review, object_pairs_hook=unique_fields)
    require(
        isinstance(verification, dict)
        and (
            verification.get("kind"), verification.get("unit_id"), verification.get("artifact_version"),
            verification.get("registration_id"), verification.get("execution_comment_id"),
            verification.get("asset_comment_id"),
        ) == ("verification", site.unit_id, version, source, execution_id, asset_id)
        and "registration_revision" in verification and verification["registration_revision"] is None
        and nonblank(verification.get("registration_revision_reason"))
        and nonblank(verification.get("reason"))
        and nonblank(verification.get("independence")),
        "review attachment does not describe independent review before the execution revision existed",
    )
    refs = verification.get("evidence_refs")
    require(
        isinstance(refs, list) and all(nonblank(ref) for ref in refs)
        and thread.reference(execution_id) in refs,
        "review is missing its original execution reference",
    )
    outcome = verification.get("outcome")
    checks = verification.get("checks")
    require(
        outcome in ("met", "not_met") and isinstance(checks, dict) and checks
        and all(isinstance(item, dict) and item.get("outcome") in ("met", "not_met", "pending")
                and nonblank(item.get("reason")) for item in checks.values())
        and outcome in {item["outcome"] for item in checks.values()},
        "review needs a supported definitive outcome and explicitly limited checks",
    )
    blind_read = verification.get("blind_first_read")
    require(
        isinstance(blind_read, dict)
        and all(nonblank(blind_read.get(key)) for key in ("source", "presentation", "verbatim")),
        "actual first-read input, presentation and original output are required",
    )

    manifest = execution["cover_assets"]
    cover_assets = validate_assets(
        asset, manifest, lambda a: bytes_for(attachment_metadata(thread, asset, a, "image/png"), read, 30 * 1024**2),
    )
    reviewed_assets = verification.get("assets")
    require(isinstance(reviewed_assets, dict), "review attachment is missing original file references")
    execution_refs = execution.get("evidence_refs")
    require(isinstance(execution_refs, list), "execution is missing evidence references")
    for role in ROLES:
        item = cover_assets[role]
        reviewed = reviewed_assets.get(role)
        stamp = "sha256:" + item["sha256"]
        require(
            isinstance(reviewed, dict)
            and (reviewed.get("attachment_id"), reviewed.get("sha256")) == (item["id"], item["sha256"])
            and (role == "original" or reviewed.get("dimensions") == "160x160")
            and stamp in execution_refs and stamp in refs,
            "reviewed file differs from the original execution",
        )
    masked = cover_assets["masked"]
    require(masked["id"] in blind_read["source"] and masked["sha256"] in blind_read["source"],
            "first-read source differs from the original 160px attachment")
    archived = reviewed_assets.get("source_zip")
    require(isinstance(archived, dict) and nonblank(archived.get("sha256"))
            and re.fullmatch(r"[0-9a-f]{64}", archived["sha256"]), "review is missing the source archive digest")
    archive = attachment_metadata(thread, asset, archived.get("attachment_id"), "application/zip")
    require(
        all(identifier in reexport["content"] for identifier in (
            archive["id"], *(asset["id"] for asset in cover_assets.values()),
        )),
        "owner re-export confirmation does not link the same source archive and cover files",
    )
    archive_bytes = bytes_for(archive, read, 64 * 1024**2)
    require(
        archive_bytes.startswith(b"PK\x03\x04") and sha256(archive_bytes).hexdigest() == archived["sha256"],
        "source archive differs from original reviewed bytes",
    )

    evidence_refs = [
        *(thread.reference(identifier) for identifier in (
            source_id, brief_id, prepare_id, adoption_id, execution_id, asset_id,
            reexport_id, verification_id, evidence_id,
        )),
        *(f"attachment:{item['id']}" for item in cover_assets.values()),
        f"attachment:{archive['id']}", f"attachment:{verification_attachment_id}",
        "sha256:" + archived["sha256"], "sha256:" + sha256(raw_review).hexdigest(),
        *refs,
    ]
    return {
        "facts": {
            "source_binding_verified": True, "original_version": version, "sample_version": version,
            "sample_px": 160, "same_source_verified": True, "independent_review_verified": True,
            "mandatory_checks_pass": outcome == "met",
        },
        "evidence_comment_id": evidence_id, "source_comment_id": source_id, "brief_comment_id": brief_id,
        "adoption_comment_id": adoption_id, "candidate_id": adoption["candidate_id"],
        "execution_comment_id": execution_id, "asset_comment_id": asset_id,
        "verification_comment_id": verification_id, "verification_attachment_id": verification_attachment_id,
        "reexport_comment_id": reexport_id, "adoption_at": adoption_at, "execution_at": execution_at,
        "verification_at": verification_at, "evidence_at": evidence_at,
        "evidence_refs": list(dict.fromkeys(evidence_refs)), "verification": verification, "cover_assets": cover_assets,
    }
