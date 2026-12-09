"""Recover Dot's original-job report from frozen, independently verified evidence."""

import hashlib
import json
import re


class ResultConflict(ValueError):
    """Hold the job for reconciliation. Never retry under a different event ID."""


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (ValueError, TypeError, OverflowError) as error:
        raise ResultConflict("invalid mailbox JSON") from error


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def freeze_result(*, job_id: str, payload_hash: str, status: str, result: dict) -> dict:
    """Return a JSON snapshot suitable for persistence before the first write."""
    if not isinstance(job_id, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", job_id):
        raise ResultConflict("invalid job_id")
    if not isinstance(payload_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", payload_hash):
        raise ResultConflict("invalid payload_hash")
    if status not in ("UNKNOWN", "REPORTED_COMPLETED") or not isinstance(result, dict):
        raise ResultConflict("invalid T5 result or report status")
    body = json.loads(_canonical(result))
    phase = body.get("phase")
    if phase not in ("delivered", "accepted", "declined"):
        raise ResultConflict("invalid T5 phase")
    if body.get("decision") != ("declined" if phase == "declined" else "approved"):
        raise ResultConflict("decision does not match phase")
    required = ["approval_ref", "handoff_id", "comment_id", "next_owner"]
    if phase == "accepted":
        required.extend(("accepted_comment_id", "next_step"))
        if body.get("accepted_comment_id") == body.get("comment_id"):
            raise ResultConflict("signature must be a separate comment")
    for key in required:
        if not isinstance(body.get(key), str) or not body[key].strip():
            raise ResultConflict(f"missing {key}")

    # Presentation, retry time, next step and outer status never create another event.
    fact = [job_id, phase, body["comment_id"]]
    if phase == "accepted":
        fact.append(body["accepted_comment_id"])
    request = dict(job_id=job_id, status=status, result_hash=_digest(body))
    return dict(**request, payload_hash=payload_hash, event_id="t5-" + _digest(fact),
                result=body, request_hash=_digest(request))


def checked_snapshot(frozen):
    if not isinstance(frozen, dict):
        raise ResultConflict("invalid frozen report")
    record = freeze_result(job_id=frozen.get("job_id"), payload_hash=frozen.get("payload_hash"),
                           status=frozen.get("status"), result=frozen.get("result"))
    # Early T5 checkpoints stored the complete event without this derived checksum.
    # Verify every original field, including result_hash, before filling it in.
    if "request_hash" not in frozen:
        frozen = dict(frozen, request_hash=record["request_hash"])
    if record != frozen:
        raise ResultConflict("frozen event or result hash changed")
    return record


def _same_delivery(left, right):
    return all(left.get(key) == right.get(key) for key in
               ("approval_ref", "decision", "handoff_id", "comment_id", "target_id", "target_type"))


def _expected(frozen, verified_accepted):
    original = checked_snapshot(frozen)
    if verified_accepted is None:
        return original
    accepted = checked_snapshot(verified_accepted)
    if (original["job_id"] != accepted["job_id"]
            or original["payload_hash"] != accepted["payload_hash"]
            or original["result"]["phase"] != "delivered"
            or accepted["result"]["phase"] != "accepted"
            or not _same_delivery(original["result"], accepted["result"])):
        raise ResultConflict("signature belongs to another delivery")
    return accepted


def _check_record(record, job_id, version):
    if (not isinstance(record, dict) or record.get("job_id") != job_id
            or type(version) is not int or version < 1
            or type(record.get("version")) is not int or record["version"] != version
            or not isinstance(record.get("event_id"), str) or not record["event_id"]
            or not isinstance(record.get("result"), dict)
            or record.get("result_hash") != _digest(record["result"])):
        raise ResultConflict(f"invalid result receipt for {job_id} version {version}")


def _check_event(record, expected):
    if any(record.get(key) != expected[key] for key in ("event_id", "status", "result_hash")):
        raise ResultConflict("event, status or content differs from frozen report")


async def _latest_version(mailbox, expected):
    job_id = expected["job_id"]
    job = await mailbox("get_job", {"job_id": job_id})
    if (not isinstance(job, dict) or job.get("job_id") != job_id
            or job.get("payload_hash") != expected["payload_hash"]
            or not isinstance(job.get("payload"), dict)
            or _digest(job["payload"]) != expected["payload_hash"]):
        raise ResultConflict("original job or payload changed")
    latest = job.get("latest_result_version")
    if type(latest) is not int or not 0 <= latest < 2**63:
        raise ResultConflict("invalid latest_result_version")
    return latest


async def _read(mailbox, expected, published_version=None):
    job_id = expected["job_id"]
    latest = await _latest_version(mailbox, expected)
    if published_version is not None and published_version > latest:
        raise ResultConflict("published version absent from original job")

    # Each mailbox operation is atomic, but get_job + publish_result has no CAS.
    # Check immutable versions, including intervening writes, never just the tip.
    matched = None
    for version in range(latest, 0, -1):
        record = await mailbox("get_result", {"job_id": job_id, "version": version})
        _check_record(record, job_id, version)
        if record["event_id"] == expected["event_id"]:
            _check_event(record, expected)
            if matched is not None or published_version not in (None, version):
                raise ResultConflict("inconsistent event version")
            matched = record
            continue
        body = record["result"]
        if not record["event_id"].startswith("t5-") and "handoff_id" not in body:
            continue
        # A mailbox writer can copy any field or event ID. Only an independently
        # verified signature may supersede a delivery, never the converse.
        if (expected["result"]["phase"] != "accepted" or body.get("phase") != "delivered"
                or not _same_delivery(body, expected["result"])):
            raise ResultConflict("reconcile conflicting milestone with the original thread")
    if published_version is not None and matched is None:
        raise ResultConflict("published event missing from exact readback")
    if latest and await _latest_version(mailbox, expected) != latest:
        raise ResultConflict("result history changed during reconciliation")
    return matched


async def read_progress(mailbox, frozen: dict, *, verified_accepted=None) -> dict | None:
    """Look for the verified milestone, retaining the native receipt and version."""
    return await _read(mailbox, _expected(frozen, verified_accepted))


async def publish_progress(mailbox, frozen: dict, *, verified_accepted=None) -> dict:
    """Publish once or recover the original version after a lost acknowledgement."""
    expected = _expected(frozen, verified_accepted)
    existing = await _read(mailbox, expected)
    if existing is not None:
        return existing
    args = {key: expected[key] for key in ("job_id", "event_id", "status", "result")}
    try:
        receipt = await mailbox("publish_result", args)
    except ValueError:
        # The Store may have rejected a competing use of E since the preflight.
        # Reconcile that version before surfacing any other validation failure.
        await _read(mailbox, expected)
        raise
    version = receipt.get("version") if isinstance(receipt, dict) else None
    _check_record(receipt, expected["job_id"], version)
    _check_event(receipt, expected)
    return await _read(mailbox, expected, version)
