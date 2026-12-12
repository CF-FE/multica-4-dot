"""Run the deployed detector on an immutable source and its optional review copy."""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE / "pace")]
from production_cycle.engine import require
from production_cycle.pause_repair import repair_pcm16


def preview(path, reference, policy, units, digest, dest):
    from audio_pace import measure_wav
    from audio_pace_policy import apply_policy, with_listening_requirement

    require(path.is_file() and path.stat().st_size <= 24_000_000, "invalid source size")
    standard = apply_policy(reference, policy)
    gaps = []
    original = measure_wav(path, standard=standard, frozen_units=units, low_runs=gaps)
    require(original["artifact_sha256"] == digest and original["effective_frames"], "source changed")
    result = dict(source=original, policy=policy)
    if original["status"] == "meets_minimum":
        return dict(result, status="review_original")
    require(original["status"] == "below_minimum", "ambiguous measurement")
    rate = original["sample_rate_hz"]
    base = Fraction(units * rate * reference["reference_effective_frames"],
                    reference["reference_units"] * reference["reference_sample_rate_hz"])
    target = max(policy["target_minimum_ratio_bps"], min(10000, policy["target_maximum_ratio_bps"]))
    # A fresh derivative should clear both the operative floor and original objective.
    # A strict > comparison also covers legacy 'exceed' criteria.
    floor = max(policy["minimum_ratio_bps"], reference["minimum_ratio_bps"])
    limit = base * 10000 / floor
    maximum = (limit.numerator - 1) // limit.denominator
    proposal = repair_pcm16(path.read_bytes(), expected_sha256=digest,
                            effective_frames=original["effective_frames"], gaps=gaps,
                            target_frames=min(maximum, int(base * 10000 / target)), max_frames=maximum)
    if proposal is None:
        return dict(result, status="no_safe_repair")
    wav, details = proposal
    require(sha256(path.read_bytes()).hexdigest() == digest, "source drift")
    # A new directory, never an existing source or another reviewer's file.
    dest.mkdir(mode=0o700)
    candidate = dest / "pause-review.wav"
    with candidate.open("xb") as f:
        f.write(wav)
    measured = measure_wav(candidate, standard=standard, frozen_units=units)
    require(measured["artifact_sha256"] == details["candidate_sha256"]
            and measured["sample_rate_hz"] == rate
            and measured["effective_frames"] == details["candidate_effective_frames"]
            and measured["effective_frames"] <= maximum
            and measured["status"] == "meets_minimum", "candidate measurement inconsistent")
    result.update(status="listening_required", repair=details, frozen_minimum_bps=reference["minimum_ratio_bps"],
                  candidate=with_listening_requirement(measured, policy))
    with (dest/"pause-review.json").open("x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    return result


def main():
    from audio_pace_policy import load_policy
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("wav", "standard", "policy", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--units", type=int, required=True)
    args = parser.parse_args()
    result = preview(args.wav, json.loads(args.standard.read_bytes()), load_policy(args.policy),
                     args.units, args.sha256, args.output)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
