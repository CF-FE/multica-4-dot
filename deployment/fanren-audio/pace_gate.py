"""Read-only remeasurement of a whole-turn failure and its same-scope predecessors."""
from copy import copy
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

from production_cycle.engine import current_failure, require
from production_cycle.evidence import attachment_metadata
from production_cycle.history import scan_history
from production_cycle.transport import checked_json

PROJECT = Path("/Users/ghy/work/github-ghy/fanren-work")
POLICY = PROJECT / "workflows/pace/project-policy.json"
MEASURE = Path(__file__).resolve().parent / "pace/dialogue_pace.py"
DETECTORS = {"rms-dbfs-minus40-10ms-trim-outer-silence": "327.68",
             "rms-184-10ms-trim-outer-silence": "184"}


class Review(dict):
    """The printable decision never contains media or makes a persistent write."""
    wav: bytes


def remeasure(host, execution_id, standard, measurement, policy, *, sources=None):
    method = standard.get("method", "rms-184-10ms-trim-outer-silence")
    require(method in DETECTORS, "unsupported historical detector; reconcile the original WAV")
    require(len(standard["slots"]) == 1, "expected a single whole-turn recording")
    slot = standard["slots"][0]
    require(measurement["segments"][0]["sha256"] == measurement["artifact_sha256"],
            "original WAV is not the whole recorded slot")
    attachments = [a for a in host.thread.comments[execution_id].get("attachments") or []
                   if a["filename"].lower().endswith(".wav") and a["comment_id"] == execution_id
                   and a["issue_id"] == host.issue]
    require(len(attachments) == 1, "missing or ambiguous original WAV; reconcile without recording")
    attachment = str(UUID(attachments[0]["id"]))
    media = attachments[0]["content_type"]
    require(media in ("audio/wave", "audio/wav", "audio/x-wav", "application/octet-stream"),
            "unexpected original WAV media type")
    meta = attachment_metadata(host.thread, host.thread.comments[execution_id], attachment, media)
    require(meta["size_bytes"] <= 24_000_000, "original exceeds review size limit")
    reference = dict(unit=standard["measurement_unit"], reference_id=standard["reference_id"],
                     reference_units=standard["reference_characters"],
                     reference_sample_rate_hz=standard["reference_sample_rate_hz"],
                     reference_effective_frames=standard["reference_effective_frames"],
                     minimum_ratio_bps=standard["minimum_ratio_bps"],
                     detector=dict(method=method, kind="frame_rms", window_ms=10,
                                   threshold_pcm16=DETECTORS[method]))
    with TemporaryDirectory(dir=host.root / "cycle/locks") as scratch:
        folder = Path(scratch)
        ref = folder / "reference.json"
        ref.write_text(json.dumps(reference))
        config = folder / "policy.json"
        config.write_bytes(policy)
        download = host.native("attachment", "download", attachment, "-o", scratch)
        require(download["id"] == attachment, "wrong attachment returned")
        files = list(folder.glob("*.[wW][aA][vV]"))
        require(len(files) == 1 and files[0].resolve() == files[0] and files[0].is_file(),
                "original attachment unavailable")
        require(files[0].stat().st_size == meta["size_bytes"], "original WAV length differs")
        require(config.read_bytes() == policy and ref.read_text() == json.dumps(reference),
                "measurement inputs changed")
        value = checked_json([sys.executable, "-I", "-B", str(MEASURE), "measure",
                              "--standard", str(ref), "--policy", str(config), "--wav", str(files[0]),
                              "--units", str(slot["pronounced_han_characters"])])
        if sources is not None and value["status"] == "below_minimum":
            sources.append((files[0].read_bytes(), reference, slot["pronounced_han_characters"]))
    require(all(value[k] == measurement[k] for k in ("artifact_sha256", "sample_rate_hz", "effective_frames"))
            and value["status"] in ("meets_minimum", "below_minimum"),
            "original WAV or independent timing mismatch; reconcile without recording")
    return dict(attachment_id=attachment, execution_comment_id=execution_id,
                minimum_ratio_bps=value["standard"]["minimum_ratio_bps"],
                **{k: value[k] for k in ("artifact_sha256", "actual_ratio_bps", "effective_frames",
                                         "sample_rate_hz", "status", "adjacent_listening_required")})


def candidate(host, reg, standard, policy, *, sources=None):
    from audio_speed_renewal import checked_audio_receipts

    state = host.pilot.current(reg, "/outcome")
    require(state["status"] == "not_met", "prior outcome changed; reconcile without recording")
    ref = state["reference"]
    item = host.pilot.current(reg, "/outcome/observations/" + str(ref["revision"]))
    require(current_failure(item, ref, reg), "prior observation superseded")
    obs = item["observation"]
    execution_id = obs["execution"]["event_id"]
    review_id = obs["verification"]["event_id"]
    execution, _ = host.thread.receipt(execution_id, "execution", host.prep["producer_id"])
    review, _ = host.thread.receipt(review_id, "verification", host.prep["reviewer_id"])
    require(obs["verification_artifact_version"] == obs["application_artifact_version"] == host.site.target_version
            and obs["execution"]["evidence_ref"] == host.thread.reference(execution_id)
            and obs["verification"]["evidence_ref"] == host.thread.reference(review_id)
            and review["checks"]["target_defect"] == "fail" and review["outcome"] == "not_met"
            and execution.get("registration_id", reg) == reg
            and execution["artifact_version"] == host.site.target_version,
            "not a verified speed failure of this version")
    checked_audio_receipts(host.pilot, host.thread, host.prep, reg, execution_id, execution, review)
    # Timing cannot repair a proven wrong word, failed voice or damaged audio.
    other_failure = any(state == "fail" for k,state in review["checks"].items() if k != "target_defect")
    measured = remeasure(host, execution_id, standard, review["speed_measurement"], policy,
                         sources=None if other_failure else sources)
    return dict(measured, registration_id=reg, artifact_version=host.site.target_version,
                verification_comment_id=review_id, observation_revision=ref["revision"])


def scope(site):
    return (site.task_id, site.unit_id, site.origin.parent_comment_id,
            *(site.facts[key] for key in ("transcript_revision", "transcript_sha256", "line_text",
                                          "voice_reference", "segment_id", "episode_id", "segments")))


def recheck(owner, reg):
    from audio_speed_renewal import carried_standard

    host = copy(owner)

    def select_scope(identifier):
        host.select(identifier)
        return scope(host.site)

    def read_standard(identifier):
        standard, _ = carried_standard(host.thread, identifier, host.prep)
        identity = {k: v for k, v in standard.items() if k != "minimum_ratio_bps"}
        return standard, identity

    attempts = []

    def evaluate(identifier, standard, policy):
        captured = []
        result = candidate(host, identifier, standard, policy, sources=captured)
        if captured:
            attempts.append((result, host.prep["reviewer_id"], captured[0], policy))
        status = result["status"]
        require(status in ("meets_minimum", "below_minimum"), "unknown pace; reconcile without recording")
        return status == "meets_minimum", result

    def predecessor(_identifier):
        prior = host.site.prior_registration_id
        if prior and host.site.question_key == "speed-" + prior:
            return prior
        return None

    result = scan_history(reg, scope=scope(owner.site), read_policy=POLICY.read_bytes,
                          select_scope=select_scope, read_standard=read_standard, evaluate=evaluate,
                          predecessor=predecessor, successor=host.find_successor)
    summary = dict(status="listening_required" if result.qualified else "below_minimum",
                registration_id=result.candidate, policy_sha256=result.policy_sha256,
                measurements=result.evaluations)
    if result.qualified:
        return summary
    # Never prefer an edit over an already qualifying historical original.
    for source, reviewer, inputs, policy in attempts:
        preview = assess_repair(host.root, source, inputs, policy)
        if preview is not None:
            report, wav = preview
            require(POLICY.read_bytes() == policy, "policy changed during repair")
            review = Review(summary)
            review.update(status="listening_required", registration_id=source["registration_id"],
                          review_kind="pause_repair", reviewer_id=reviewer, repair=report,
                          source=source, request_registration_id=reg)
            review.wav = wav
            return review
    require(sha256(POLICY.read_bytes()).hexdigest() == result.policy_sha256,
            "policy changed during repair")
    return summary


def assess_repair(root, source, inputs, policy):
    wav, reference, units = inputs
    with TemporaryDirectory(dir=root / "cycle/locks") as tmp:
        scratch = Path(tmp).resolve()
        source_file = scratch/"source.wav"
        source_file.write_bytes(wav)
        (scratch/"standard.json").write_text(json.dumps(reference))
        (scratch/"policy.json").write_bytes(policy)
        dest = scratch/"derived"
        result = checked_json([sys.executable, "-I", "-B", str(Path(__file__).with_name("pause_preview.py")),
                               "--wav", str(source_file), "--sha256", source["artifact_sha256"],
                               "--standard", str(scratch/"standard.json"), "--policy", str(scratch/"policy.json"),
                               "--units", str(units), "--output", str(dest)])
        require(result["source"]["effective_frames"] == source["effective_frames"]
                and result["source"]["artifact_sha256"] == source["artifact_sha256"]
                and result["policy"] == json.loads(policy.decode("utf-8-sig")), "changed repair inputs")
        if result["status"] == "no_safe_repair":
            return None
        require(result["status"] == "listening_required", "repair needs reconciliation")
        copy_bytes = (dest/"pause-review.wav").read_bytes()
        require(sha256(copy_bytes).hexdigest() == result["candidate"]["artifact_sha256"]
                == result["repair"]["candidate_sha256"], "changed derivative")
        return result, copy_bytes
