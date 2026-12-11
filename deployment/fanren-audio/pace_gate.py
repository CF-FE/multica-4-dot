"""Read-only remeasurement of a whole-turn failure and its same-scope predecessors."""
from copy import copy
import json
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

from production_cycle.engine import current_failure, require
from production_cycle.transport import checked_json

PROJECT = Path("/Users/ghy/work/github-ghy/fanren-work")
POLICY = PROJECT / "workflows/pace/project-policy.json"
MEASURE = Path(__file__).resolve().parent / "pace/dialogue_pace.py"
DETECTORS = {"rms-dbfs-minus40-10ms-trim-outer-silence": "327.68",
             "rms-184-10ms-trim-outer-silence": "184"}


def remeasure(host, execution_id, standard, measurement, policy):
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
        require(config.read_bytes() == policy and ref.read_text() == json.dumps(reference),
                "measurement inputs changed")
        value = checked_json([sys.executable, "-I", "-B", str(MEASURE), "measure",
                              "--standard", str(ref), "--policy", str(config), "--wav", str(files[0]),
                              "--units", str(slot["pronounced_han_characters"])])
    require(all(value[k] == measurement[k] for k in ("artifact_sha256", "sample_rate_hz", "effective_frames"))
            and value["status"] in ("meets_minimum", "below_minimum"),
            "original WAV or independent timing mismatch; reconcile without recording")
    return dict(attachment_id=attachment, execution_comment_id=execution_id,
                minimum_ratio_bps=value["standard"]["minimum_ratio_bps"],
                **{k: value[k] for k in ("artifact_sha256", "actual_ratio_bps", "effective_frames",
                                         "sample_rate_hz", "status", "adjacent_listening_required")})


def candidate(host, reg, standard, policy):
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
    measured = remeasure(host, execution_id, standard, review["speed_measurement"], policy)
    return dict(measured, registration_id=reg, artifact_version=host.site.target_version,
                verification_comment_id=review_id, observation_revision=ref["revision"])


def scope(site):
    return (site.task_id, site.unit_id, site.origin.parent_comment_id,
            *(site.facts[key] for key in ("transcript_revision", "transcript_sha256", "line_text",
                                          "voice_reference", "segment_id", "episode_id", "segments")))


def recheck(owner, reg):
    from audio_speed_renewal import carried_standard

    policy = POLICY.read_bytes()
    host = copy(owner)
    seen, measurements = set(), []
    reference = None
    while True:
        require(reg not in seen, "cycle in audio predecessors")
        seen.add(reg)
        host.select(reg)
        require(scope(host.site) == scope(owner.site), "different frozen recording scope")
        standard, _ = carried_standard(host.thread, reg, host.prep)
        identity = {k: v for k, v in standard.items() if k != "minimum_ratio_bps"}
        require(reference is None or reference == identity, "different measurement reference")
        reference = identity
        result = candidate(host, reg, standard, policy)
        measurements.append(result)
        if result["status"] == "meets_minimum":
            break
        prior = host.site.prior_registration_id
        if not prior or host.site.question_key != "speed-" + prior:
            break
        require(host.find_successor(prior) == reg, "ambiguous recording lineage")
        reg = prior
    require(POLICY.read_bytes() == policy, "pace policy changed during recheck")
    return dict(status="listening_required" if result["status"] == "meets_minimum" else "below_minimum",
                registration_id=reg, policy_sha256=sha256(policy).hexdigest(), measurements=measurements)
