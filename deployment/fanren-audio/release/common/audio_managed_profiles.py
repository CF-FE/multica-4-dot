"""Match new exact whole-slot tickets against a protected project capability."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
import re
from uuid import NAMESPACE_URL, UUID, uuid5

KINDS = frozenset(("managed_speed_renewal", "managed_private_retake"))
CONTROL_KEY = "audio_managed_profiles"
PROFILE_FIELDS = frozenset(("issue_id", "unit_id", "slot_id", "transcript_revision", "transcript_sha256",
                            "line_sha256", "voices", "profile", "excluded_registrations", "excluded_versions"))
TICKET_FIELDS = frozenset(("workspace_id", "project_id", "issue_id", "thread_id", "producer_id", "unit_id",
                           "artifact_version", "registration_id", "registration_revision", "target_revision",
                           "grant_id", "frozen_at", "scope", "slot_ids", "indexes", "adjustments", "reuse",
                           "source_registration_id", "artifact_sha256", "ticket_kind"))
OPTIONAL_TICKET_FIELDS = frozenset(("window",))
SCOPE_FIELDS = frozenset(("episode_id", "segment_id", "transcript_revision", "transcript_sha256", "line_text",
                          "voice_reference", "defect_ref", "action_authorization_ref", "required_checks",
                          "preservation_checks", "segments", "max_generation_per_segment", "retake_instruction",
                          "speed_adjustments", "speed_standard"))
COORDINATES = ("workspace_id", "project_id", "issue_id", "registration_id", "target_revision")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def uid(value):
    try:
        return isinstance(value, str) and UUID(value).int > 0 and str(UUID(value)) == value
    except ValueError:
        return False


def digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def label(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value) is not None


def instant(value):
    require(isinstance(value, str), "expected the original UTC freeze timestamp")
    dt = datetime.fromisoformat(value)
    require(dt.utcoffset() == timedelta(0), "the managed audio time must be explicit UTC")
    return dt


def validate_profile(item):
    require(isinstance(item, dict) and set(item) == PROFILE_FIELDS, "invalid managed audio profile fields")
    require(uid(item["issue_id"]) and label(item["unit_id"]) and label(item["slot_id"])
            and label(item["transcript_revision"]) and digest(item["transcript_sha256"]) and digest(item["line_sha256"])
            and item["profile"] in ("episode", "project_cast"), "invalid managed profile coordinates")
    voices = item["voices"]
    require(isinstance(voices, dict) and voices and set(voices) <= KINDS
            and all(isinstance(v, str) and v.strip() for v in voices.values()), "invalid managed profile voice bindings")
    for key, check in (("excluded_registrations", uid), ("excluded_versions", label)):
        rows = item[key]
        require(isinstance(rows, list) and all(map(check, rows)) and len(set(rows)) == len(rows),
                "invalid legacy route exclusions")
    return item


def settings(policy):
    config = policy.get(CONTROL_KEY)
    if config is None:
        return None, []
    require(isinstance(config, dict) and set(config) == {"enabled_at", "bindings"}
            and isinstance(config["bindings"], list), "invalid managed audio policy")
    enabled_at = config["enabled_at"]
    if enabled_at is not None:
        instant(enabled_at)
    bindings = [validate_profile(item) for item in config["bindings"]]
    indexes = [(item["issue_id"], item["slot_id"]) for item in bindings]
    require(len(indexes) == len(set(indexes)), "ambiguous managed audio profile binding")
    return enabled_at, bindings


def catalog(policy, issue=None):
    enabled_at, bindings = settings(policy)
    if issue is not None:
        require(uid(issue), "expected the original native Issue UUID")
    selected = [{k: v for k, v in item.items() if k != "profile"} for item in bindings
                if issue is None or item["issue_id"] == issue]
    return {"workspace_id": policy["workspace_id"], "project_id": policy["project_id"],
            "enabled_at": enabled_at, "profiles": selected}


def profile_for(policy, site):
    config = policy.get(CONTROL_KEY)
    if not isinstance(config, dict) or not isinstance(config.get("bindings"), list):
        return None
    if (site["workspace_id"], site["project_id"]) != (policy["workspace_id"], policy["project_id"]):
        return None
    matches = [validate_profile(item) for item in config["bindings"] if isinstance(item, dict)
               and (item.get("issue_id"), item.get("slot_id")) == (site["issue_id"], site["slot_id"])]
    require(len(matches) <= 1, "ambiguous managed profile for the original issue and slot")
    if not matches or site["registration_id"] in matches[0]["excluded_registrations"]:
        return None
    return matches[0]


def entry_enabled(policy, site):
    profile = profile_for(policy, site)
    if profile is None:
        return False
    enabled_at, _ = settings(policy)
    return enabled_at is not None


def source_grant(ticket, slot):
    source = [ticket[k] for k in ("workspace_id", "project_id", "issue_id", "unit_id",
                                  "source_registration_id", "artifact_sha256")] + [slot]
    blob = json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return str(uuid5(NAMESPACE_URL, "urn:decision-service:project-rules:fanren-managed-source-slot:" + blob))


def checked_scope(policy, site, artifact_version, kind, scope):
    """Check a proposed profile before a live target exists; never construct a ticket."""
    profile = profile_for(policy, site)
    enabled_at, _ = settings(policy)
    require(enabled_at is not None and profile is not None and kind in profile["voices"],
            "managed audio execution is closed for this original slot")
    require(label(artifact_version) and artifact_version not in profile["excluded_versions"],
            "managed ticket differs from the original source, scope or cutover")
    episode, sep, segment = profile["unit_id"].partition(":") if isinstance(profile["unit_id"], str) else ("", "", "")
    require(isinstance(scope, dict) and set(scope) <= SCOPE_FIELDS and sep
            and (scope.get("episode_id"), scope.get("segment_id")) == (episode, segment),
            "invalid original managed audio scope")
    text = scope.get("line_text")
    require(isinstance(text, str) and text.strip() and scope.get("segments") == [text]
            and type(scope.get("max_generation_per_segment")) is int and scope["max_generation_per_segment"] == 1
            and (scope.get("transcript_revision"), scope.get("transcript_sha256"), scope.get("voice_reference"),
                 sha256(text.encode("utf-8")).hexdigest()) ==
                (profile["transcript_revision"], profile["transcript_sha256"], profile["voices"][kind], profile["line_sha256"]),
            "managed ticket alters the exact original text, voice, or one-generation cap")
    return profile


def checked_ticket(policy, site, ticket):
    kind = ticket.get("ticket_kind")
    fields = TICKET_FIELDS
    if kind == "managed_private_retake":
        fields |= {"approval_request_id", "approval_ref"}
    require(kind in KINDS and fields <= set(ticket) <= fields | OPTIONAL_TICKET_FIELDS,
            "invalid managed audio ticket fields")
    profile = checked_scope(policy, site, ticket["artifact_version"], kind, ticket["scope"])
    enabled_at, _ = settings(policy)
    require(all(type(ticket[k]) is type(site[k]) and ticket[k] == site[k] for k in COORDINATES)
            and all(uid(ticket[k]) for k in ("thread_id", "producer_id", "registration_id", "source_registration_id"))
            and ticket["producer_id"] == policy["owner_id"]
            and ticket["source_registration_id"] != ticket["registration_id"]
            and digest(ticket["artifact_sha256"])
            and type(ticket["registration_revision"]) is int and ticket["registration_revision"] >= site["target_revision"]
            and ticket["unit_id"] == profile["unit_id"]
            and instant(ticket["frozen_at"]) > instant(enabled_at),
            "managed ticket differs from the original source, scope or cutover")
    indexes = ticket["indexes"]
    slot = profile["slot_id"]
    require(ticket["grant_id"] == source_grant(ticket, slot)
            and ticket["slot_ids"] == [slot] and isinstance(indexes, list) and len(indexes) == 1
            and type(indexes[0]) is int and indexes[0] == 0 and ticket["reuse"] == {},
            "managed ticket must preserve one original source claim and whole slot")
    scope = ticket["scope"]
    adjustments = ticket["adjustments"]
    require(isinstance(adjustments, dict) and set(adjustments) == {"0"} and isinstance(adjustments["0"], str)
            and adjustments["0"].strip() and len(adjustments["0"]) <= 4096, "invalid frozen instruction")
    if kind == "managed_speed_renewal":
        require(adjustments == scope.get("speed_adjustments") and
                ("retake_instruction" not in scope or scope["retake_instruction"] == adjustments["0"]),
                "same-voice speed renewal does not match the approved instruction")
    else:
        approval_id = ticket["approval_request_id"]
        expected_ref = f'decision-service:{ticket["project_id"]}:approval:{approval_id}'
        require(isinstance(approval_id, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}", approval_id)
                and ticket["approval_ref"] == expected_ref
                and adjustments["0"] == scope.get("retake_instruction") and "speed_adjustments" not in scope,
                "managed private approval does not match the approved source or instruction")
    return profile
