"""Inspect a source WAV and separate technical findings from content evidence."""

from array import array
from collections.abc import Mapping
from hashlib import sha256
from io import BytesIO
from math import sqrt
from pathlib import Path
import sys
import wave


PCM16_FULL_SCALE = 32768
WINDOW_MS = 20
ABSOLUTE_LOW_RMS = 52
LONG_LOW_SECONDS = 3
LONG_TAIL_SECONDS = 1
DC_LIMIT = PCM16_FULL_SCALE / 100
ACTIVE_TAIL_MIN_RMS = 120
LIMIT_REASONS = {"length", "max_length", "max_new_tokens", "token_limit"}
END_REASONS = {"end_of_sequence", "eos", "eos_token", "stop", "stop_sequence"}
INTERRUPTED_REASONS = {"aborted", "cancelled", "canceled", "error", "forced_stop", "timeout"}
CONTENT_STATES = {"verified", "defect", "pending"}


def _signal(samples, rate):
    window = max(1, round(rate * WINDOW_MS / 1000))
    energies = []
    for offset in range(0, len(samples), window):
        section = samples[offset:offset + window]
        mean = sum(section) / len(section)
        square_mean = sum(sample * sample for sample in section) / len(section)
        energies.append((len(section), sqrt(max(0, square_mean - mean * mean))))

    ordered_rms = sorted(rms for _, rms in energies)
    p90 = ordered_rms[(len(ordered_rms) - 1) * 9 // 10]
    low_limit = max(ABSOLUTE_LOW_RMS, p90 * 0.05)
    low_run = longest_low = 0
    for count, rms in energies:
        low_run = low_run + count if rms < low_limit else 0
        longest_low = max(longest_low, low_run)

    # Inspect full final windows ending at EOF, even if the regular grid leaves
    # a partial window. Use AC energy so a DC offset cannot mimic speech.
    last_levels = []
    for end in (len(samples) - window, len(samples)):
        section = samples[max(0, end - window):end] if end > 0 else samples[:0]
        if len(section) != window:
            continue
        mean = sum(section) / window
        square_mean = sum(sample * sample for sample in section) / window
        last_levels.append(sqrt(max(0, square_mean - mean * mean)))
    active_tail = len(last_levels) == 2 and min(last_levels) >= max(ACTIVE_TAIL_MIN_RMS, p90 * 0.12)
    dc = sum(samples) / len(samples)
    risks = []
    if abs(dc) >= DC_LIMIT:
        risks.append("dc_offset")
    if max(ordered_rms) < low_limit:
        risks.append("no_clear_signal")
    if longest_low >= rate * LONG_LOW_SECONDS:
        risks.append("long_low_energy")
    if low_run >= rate * LONG_TAIL_SECONDS:
        risks.append("long_silent_tail")
    if active_tail:
        risks.append("active_tail")
    return {
        "dc_pcm16": round(dc, 2),
        "p90_ac_rms_pcm16": round(p90, 2),
        "low_energy_threshold_pcm16": round(low_limit, 2),
        "longest_low_energy_seconds": round(longest_low / rate, 4),
        "trailing_low_energy_seconds": round(low_run / rate, 4),
        "final_ac_rms_pcm16": [round(value, 2) for value in last_levels],
        "risks": risks,
    }


def _audio(blob, digest, expected_digest):
    result = {"sha256": digest, "risks": [], "channel_metrics": []}
    if expected_digest is not None and expected_digest != digest:
        result["risks"].append("artifact_digest_mismatch")
    try:
        with wave.open(BytesIO(blob), "rb") as source:
            channels = source.getnchannels()
            rate = source.getframerate()
            frames = source.getnframes()
            if source.getsampwidth() != 2 or channels not in (1, 2):
                result["risks"].append("unsupported_pcm_format")
                return result
            pcm = source.readframes(frames)
            if not frames or len(pcm) != frames * channels * 2 or source.readframes(1):
                result["risks"].append("incomplete_pcm")
                return result
    except (wave.Error, EOFError) as exc:
        result["risks"].append("invalid_wav")
        result["error"] = str(exc)
        return result

    samples = array("h", pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    for channel in range(channels):
        metrics = _signal(samples[channel::channels], rate)
        result["channel_metrics"].append(metrics)
        result["risks"].extend(risk for risk in metrics["risks"] if risk not in result["risks"])
    result.update(sample_rate_hz=rate, frames=frames, duration_seconds=round(frames / rate, 4))
    return result


def _generation(metadata, audio):
    result = {
        "terminal_reason": None,
        "termination": "not_reported",
        "cap_status": "unknown",
        "risks": [],
    }
    if metadata is None:
        return result
    if not isinstance(metadata, Mapping):
        result["risks"].append("invalid_generation_evidence")
        return result

    limit = metadata.get("max_new_tokens")
    stride = metadata.get("samples_per_frame")
    tokens = metadata.get("generated_tokens")
    rate = metadata.get("sample_rate_hz")
    for value in (limit, stride, tokens, rate):
        if value is not None and (type(value) is not int or value < 1):
            result["risks"].append("invalid_generation_evidence")
            return result
    reason = metadata.get("terminal_reason")
    if reason is not None and (not isinstance(reason, str) or not reason.strip()):
        result["risks"].append("invalid_generation_evidence")
        return result
    result.update(max_new_tokens=limit, samples_per_frame=stride, generated_tokens=tokens)
    reason = reason.strip().lower() if reason else None
    result["terminal_reason"] = reason

    if reason in LIMIT_REASONS:
        result["termination"] = "reported_limit"
    elif reason in END_REASONS:
        result["termination"] = "reported_end"
    elif reason in INTERRUPTED_REASONS:
        result["termination"] = "reported_interruption"
        result["risks"].append("generation_interrupted")
    elif reason:
        result["termination"] = "unrecognized"

    frames = audio.get("frames")
    cap_threshold = None
    if rate is not None and frames is not None and rate != audio["sample_rate_hz"]:
        result["risks"].append("generation_sample_rate_mismatch")
    elif limit is not None and stride is not None and frames is not None:
        # Depending on the codec, one step can be consumed by its terminal
        # token. The decoded frame count is an inference, not a finish reason.
        cap_threshold = max(1, limit - 1) * stride
        result["cap_threshold_pcm_frames"] = cap_threshold

    if reason in LIMIT_REASONS or (tokens is not None and limit is not None and tokens >= limit):
        result["cap_status"] = "reported_limit" if reason in LIMIT_REASONS else "token_count_at_limit"
        result["risks"].append("generation_cap_reached")
    elif cap_threshold is not None and frames >= cap_threshold:
        result["cap_status"] = "inferred_from_pcm_length"
        result["risks"].append("generation_cap_suspected")
    elif cap_threshold is not None or (tokens is not None and limit is not None):
        result["cap_status"] = "below_limit"
    elif reason in END_REASONS:
        result["cap_status"] = "reported_end"
    return result


def _content(evidence, digest, expected_text_sha256):
    result = {"binding": "absent", "words": "pending", "tail": "pending"}
    if evidence is None:
        return result
    if (not isinstance(evidence, Mapping) or evidence.get("artifact_sha256") != digest or
            (expected_text_sha256 is not None and evidence.get("text_sha256") != expected_text_sha256)):
        result["binding"] = "unverified"
        return result
    result["binding"] = "matched"
    for field in ("words", "tail"):
        state = evidence.get(field)
        if isinstance(state, str) and state in CONTENT_STATES:
            result[field] = state
    return result


def check_audio(path, *, expected_sha256=None, generation=None, content=None, expected_text_sha256=None):
    """Read an immutable snapshot and check whether its integrity is evidenced.

    The caller must authenticate generation metadata and any word-for-word or
    tail assessment before passing it. Content is bound to the WAV digest and
    optionally the caller's frozen-text digest. ASR alone never supplies either
    assessment. A verified result is only an integrity result.
    """
    blob = Path(path).read_bytes()
    digest = sha256(blob).hexdigest()
    audio_result = _audio(blob, digest, expected_sha256)
    generation_result = _generation(generation, audio_result)
    content_result = _content(content, digest, expected_text_sha256)
    assessments = (content_result["words"], content_result["tail"])
    if audio_result["risks"] or generation_result["risks"]:
        status = "technical_hold"
    elif "defect" in assessments:
        status = "content_defect"
    elif assessments == ("verified", "verified") and generation_result["cap_status"] != "unknown":
        status = "verified"
    else:
        status = "awaiting_evidence"
    return {
        "status": status,
        "allow_speed_edit": status == "verified",
        "integrity_pass": status == "verified",
        "audio": audio_result,
        "generation": generation_result,
        "content": content_result,
    }
