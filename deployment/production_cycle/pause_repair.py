"""Shorten quiet portions of caller-measured pauses to create a review copy."""

from array import array
from hashlib import sha256
from io import BytesIO
import sys
import wave


def _quiet_ranges(samples, start, end):
    """Yield near-digital silence. Even a single louder sample breaks a range."""
    first = start
    for i in range(start, end):
        if abs(samples[i]) > 3:
            if first < i:
                yield first, i
            first = i + 1
    if first < end:
        yield first, end


def _find_cut(samples, gap, limit, step, guard):
    best, score = None, (0, 0)
    if limit < step:
        return None
    for first, last in _quiet_ranges(samples, *gap):
        low, high = first + guard, last - guard
        if high - low < max(step, score[0]):
            continue
        # For each position within a 10 ms block, legal end positions advance
        # monotonically with the start. This visits each sample at most twice.
        for initial in range(low, min(low + step, high - step + 1)):
            end_cursor, best_end = initial, None
            for start in range(initial, high - step + 1, step):
                while end_cursor + step <= min(high, start + limit):
                    end_cursor += step
                    if samples[end_cursor] == 0:
                        best_end = end_cursor
                if samples[start - 1] != 0 or best_end is None or best_end <= start:
                    continue
                candidate = (best_end - start, -abs(start + best_end - first - last))
                if candidate > score:
                    best, score = (start, best_end), candidate
    return best


def _length(cut):
    return 0 if cut is None else cut[1] - cut[0]


def repair_pcm16(
    wav: bytes,
    *,
    expected_sha256: str,
    effective_frames: int,
    gaps: list[tuple[int, int]],
    target_frames: int,
    max_frames: int,
) -> tuple[bytes, dict] | None:
    """Return derived WAV bytes and their provenance when a safe cut is possible.

    Gaps are sorted interior half-open frame ranges from the source measurement.
    Target and maximum refer to the desired effective frame count. Remeasure the
    output using the same frozen detector before routing it for listening review.
    Invalid input raises ValueError. An unnecessary or infeasible repair returns
    None. Neither result establishes audibility, adoption, or execution rights.
    """
    if not isinstance(wav, bytes) or not 0 < len(wav) <= 24_000_000:
        raise ValueError("expected WAV bytes within the repair limit")
    if sha256(wav).hexdigest() != expected_sha256:
        raise ValueError("WAV source digest differs")
    try:
        with wave.open(BytesIO(wav), "rb") as source:
            if (source.getnchannels(), source.getsampwidth(), source.getcomptype()) != (1, 2, "NONE"):
                raise ValueError("pause repair requires mono uncompressed PCM16 WAV")
            rate, frame_count = source.getframerate(), source.getnframes()
            if not 8000 <= rate <= 96000 or rate % 100 or not 0 < frame_count <= 120 * rate:
                raise ValueError("pause repair requires 8–96 kHz, whole 10 ms windows and at most 120 seconds")
            raw = source.readframes(frame_count + 1)
    except (EOFError, wave.Error) as exc:
        raise ValueError("invalid PCM WAV") from exc
    if len(raw) != 2 * frame_count:
        raise ValueError("invalid PCM frame payload length")
    if (any(type(value) is not int for value in (effective_frames, target_frames, max_frames))
            or not 0 < effective_frames <= frame_count or not 0 < target_frames <= max_frames):
        raise ValueError("invalid effective, target or maximum frame count")
    if not isinstance(gaps, list):
        raise ValueError("expected a list of measured gaps")
    prior_end = total_gap_frames = 0
    for gap in gaps:
        if (not isinstance(gap, (list, tuple)) or len(gap) != 2
                or any(type(value) is not int for value in gap)):
            raise ValueError("invalid measured gap")
        start, end = gap
        if start < prior_end or not 0 < start < end < frame_count:
            raise ValueError("expected sorted, non-overlapping interior gaps")
        total_gap_frames += end - start
        prior_end = end
    if (total_gap_frames >= effective_frames
            or (gaps and gaps[-1][1] - gaps[0][0] >= effective_frames)):
        raise ValueError("measured gaps exceed effective speech span")

    step = rate // 100
    minimum = max(0, (effective_frames - max_frames + step - 1) // step) * step
    desired = max(minimum, (effective_frames - target_frames) // step * step)
    if not desired:
        return None
    pcm = array("h", raw)
    if sys.byteorder == "big":
        pcm.byteswap()

    # Keep at least 200 ms and a quarter of each measured gap. Keep at least
    # 30 ms of near-digital silence on either side of each zero-to-zero join.
    planned = []
    for start, end in gaps:
        length = end - start
        cap = min(length - 20 * step, length * 3 // 4)
        cut = _find_cut(pcm, (start, end), cap // step * step, step, 3 * step)
        if cut:
            planned.append(((start, end), cut))
    capacity = sum(_length(cut) for _, cut in planned)
    if not capacity or capacity < minimum:
        return None

    cuts = []
    remaining, available = min(capacity, desired), capacity
    for gap, maximum_cut in planned:
        limit = _length(maximum_cut)
        share = remaining * limit // available // step * step
        cut = maximum_cut if share >= limit else _find_cut(pcm, gap, share, step, 3 * step)
        cuts.append(cut)
        remaining -= _length(cut)
        available -= limit
    for i, (gap, maximum_cut) in enumerate(planned):
        if not remaining:
            break
        old = _length(cuts[i])
        cap = old + remaining
        cut = maximum_cut if cap >= _length(maximum_cut) else _find_cut(pcm, gap, cap, step, 3 * step)
        if _length(cut) > old:
            cuts[i] = cut
            remaining -= _length(cut) - old
    # A sparse set of zero crossings can make precise durations unattainable.
    # Prefer the smallest remaining increase that reaches the maximum duration.
    removed_frames = sum(map(_length, cuts))
    while removed_frames < minimum:
        increments = [(_length(maximum) - _length(cuts[i]), i)
                      for i, (_, maximum) in enumerate(planned)
                      if _length(maximum) > _length(cuts[i])]
        needed = minimum - removed_frames
        increment, i = min(increments, key=lambda item: (item[0] < needed, abs(item[0] - needed)))
        cuts[i] = planned[i][1]
        removed_frames += increment
    if not removed_frames or removed_frames >= effective_frames:
        return None

    retained_pcm = bytearray()
    cursor = 0
    details = []
    for (gap, _), cut in zip(planned, cuts):
        if cut is None:
            continue
        start, end = cut
        retained_pcm.extend(raw[2 * cursor:2 * start])
        details.append({
            "start_frame": start, "end_frame_exclusive": end, "join_frame": len(retained_pcm) // 2,
            "frames": end - start, "max_abs_pcm16": max(map(abs, pcm[start:end])),
            "original_gap_frames": gap[1] - gap[0], "retained_gap_frames": gap[1] - gap[0] - (end - start),
        })
        cursor = end
    retained_pcm.extend(raw[2 * cursor:])
    with BytesIO() as output:
        with wave.open(output, "wb") as derived:
            derived.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            derived.writeframes(retained_pcm)
        result = output.getvalue()
    return result, {
        "engine": "pause-repair-v1", "source_sha256": expected_sha256,
        "candidate_sha256": sha256(result).hexdigest(), "sample_rate_hz": rate,
        "source_frames": frame_count, "candidate_frames": frame_count - removed_frames,
        "source_effective_frames": effective_frames,
        "candidate_effective_frames": effective_frames - removed_frames,
        "removed_frames": removed_frames, "cuts": details,
    }
