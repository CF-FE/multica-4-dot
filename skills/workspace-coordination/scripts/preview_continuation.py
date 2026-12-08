"""Preview one handoff from a local JSON snapshot or a historical export.

The JSON input contains scope (instance/workspace/project/issue IDs), cutoff
(ISO 8601 with timezone), and items. Each item binds its origin, authorization,
and named execution sources to the same target: handoff, owner, purpose,
request, expected result, and optional version. Use --normalize on an export
to see the v1 input shape. The preview never contacts an execution source.
"""

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys


SCOPE_FIELDS = ("instance_id", "workspace_id", "project_id", "issue_id")
TARGET_FIELDS = ("handoff_id", "owner", "purpose", "request", "expected_result")
READ_STATES = {"confirmed", "received", "in_flight", "not_accepted", "unknown", "conflict"}


def object_value(value, label):
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def rows(value, label):
    if not isinstance(value, list):
        raise ValueError(f"{label} must be an array")
    return value


def string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def strings(value, label):
    return [string(entry, label) for entry in rows(value, label)]


def choice(value, options, label):
    value = string(value, label)
    if value not in options:
        raise ValueError(f"{label}: unexpected value {value!r}")
    return value


def instant(value, label):
    try:
        parsed = datetime.fromisoformat(string(value, label).replace("Z", "+00:00"))
        if parsed.utcoffset() is not None:
            return parsed
    except ValueError:
        pass
    raise ValueError(f"{label} must be an ISO 8601 timestamp with timezone")


def preview_continuation(snapshot):
    """Return deterministic advisory decisions. Each item is evaluated independently."""
    snapshot = object_value(snapshot, "snapshot")
    if type(snapshot.get("schema_version")) is not int or snapshot["schema_version"] != 1:
        raise ValueError("snapshot.schema_version must be 1")
    cutoff = instant(snapshot.get("cutoff"), "cutoff")
    scope = object_value(snapshot.get("scope"), "scope")
    for key in SCOPE_FIELDS:
        string(scope.get(key), f"scope.{key}")
    results = []
    seen = set()
    for item in rows(snapshot.get("items"), "items"):
        item = object_value(item, "item")
        item_id = string(item.get("id"), "item.id")
        if item_id in seen:
            raise ValueError(f"duplicate item: {item_id}")
        seen.add(item_id)
        results.append(preview_item(item_id, item, scope, cutoff))
    return {"schema_version": 1, "scope": scope, "cutoff": snapshot["cutoff"], "items": results}


def preview_item(item_id, item, scope, cutoff):
    target = object_value(item.get("target"), f"{item_id}.target")
    for key in TARGET_FIELDS:
        string(target.get(key), f"{item_id}.target.{key}")
    if "version" in target:
        string(target["version"], f"{item_id}.target.version")
    binding = {"scope": scope, "target": target}
    origin = object_value(item.get("origin"), f"{item_id}.origin")
    provenance = choice(origin.get("state"), {"native", "cached", "unknown"}, f"{item_id}.origin.state")
    auth = object_value(item.get("authorization"), f"{item_id}.authorization")
    auth_state = choice(auth.get("state"), {"current", "unknown", "revoked", "changed"},
                        f"{item_id}.authorization.state")
    sources = strings(item.get("required_sources"), f"{item_id}.required_sources")
    if not sources or len(set(sources)) != len(sources):
        raise ValueError(f"{item_id}.required_sources must contain distinct source names")

    def evidence(entry, label):
        """Keep references visible at the cutoff and require the exact action binding."""
        if instant(entry.get("observed_at"), f"{item_id}.{label}.observed_at") > cutoff:
            return False, []
        refs = strings(entry.get("refs"), f"{item_id}.{label}.refs")
        return bool(refs) and entry.get("binding") == binding, refs

    origin_matches, origin_refs = evidence(origin, "origin")
    auth_matches, auth_refs = evidence(auth, "authorization")
    result = {"id": item_id, **{key: target[key] for key in TARGET_FIELDS},
              "evidence_refs": list(dict.fromkeys(origin_refs + auth_refs))}
    if "version" in target:
        result["version"] = target["version"]

    def decide(action, reason, resume_when=None, **details):
        result.update(action=action, reason=reason, **details)
        if resume_when:
            result["resume_when"] = resume_when
        return result

    if provenance == "unknown" or not origin_matches:
        return decide("reconcile", "original_handoff_unavailable", "recover_original_handoff")
    if auth_matches and auth_state in {"revoked", "changed"}:
        return decide("stop", "authorization_" + auth_state, "use_current_handoff_if_authorized")
    if not auth_matches or auth_state != "current":
        return decide("reconcile", "current_authorization_unverified", "verify_current_action_and_owner",
                      historical_obligation=provenance == "cached")

    coverage = {}
    accepted = []
    inflight = []
    conflict = False
    for entry in rows(item.get("readback"), f"{item_id}.readback"):
        entry = object_value(entry, f"{item_id}.readback")
        source = choice(entry.get("source"), sources, f"{item_id}.readback.source")
        state = choice(entry.get("state"), READ_STATES, f"{item_id}.{source}.state")
        if type(entry.get("complete")) is not bool:
            raise ValueError(f"{item_id}.{source}.complete must be boolean")
        matches, refs = evidence(entry, source)
        if not refs:
            continue
        result["evidence_refs"].extend(refs)
        if not matches or state == "conflict":
            conflict = True
            continue
        original_ref = None
        if state in {"confirmed", "received", "in_flight"}:
            original_ref = string(entry.get("original_ref"), f"{item_id}.{source}.original_ref")
        if state in {"confirmed", "received"}:
            accepted.append(original_ref)
        if state == "in_flight":
            inflight.append(original_ref)
        assessment = (state, entry["complete"], original_ref)
        if source in coverage and coverage[source] != assessment:
            conflict = True
        coverage[source] = assessment

    result["evidence_refs"] = list(dict.fromkeys(result["evidence_refs"]))
    complete = len(coverage) == len(sources) and all(entry[1] for entry in coverage.values())
    states = {entry[0] for entry in coverage.values()}
    accepted = list(dict.fromkeys(accepted))
    inflight = list(dict.fromkeys(inflight))
    if conflict or len(accepted) > 1 or len(inflight) > 1 or (accepted and inflight):
        return decide("reconcile", "conflicting_readback", "resolve_conflicting_evidence")
    if accepted:
        if complete and "confirmed" in states and not states.intersection({"unknown", "not_accepted"}):
            completion = object_value(item.get("completion"), f"{item_id}.completion")
            action = choice(completion.get("action"), {"handoff", "scan_remaining"},
                            f"{item_id}.completion.action")
            result["owner"] = string(completion.get("owner"), f"{item_id}.completion.owner")
            details = {"original_ref": accepted[0]}
            if action == "scan_remaining":
                details["remaining"] = strings(completion.get("remaining"), f"{item_id}.completion.remaining")
                details["reservations"] = strings(completion.get("reservations"),
                                                 f"{item_id}.completion.reservations")
            return decide(action, "confirmed_result", **details)
        return decide("reconcile", "receipt_pending_readback", "verify_original_receipt",
                      original_ref=accepted[0])
    if inflight:
        return decide("follow_existing", "verified_in_flight", "read_original_run_or_job",
                      original_ref=inflight[0])
    if complete and states == {"not_accepted"}:
        return decide("continue_missing", "verified_not_accepted")
    return decide("reconcile", "acceptance_unknown", "verify_readback_scope_and_acceptance")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="v1 JSON snapshot or historical export directory")
    parser.add_argument("--export", choices=("clou48", "p004"), help="read the corresponding historical export")
    parser.add_argument("--instance", help="verified Multica instance for the historical export")
    parser.add_argument("--project", help="verified project ID (required for the P004 export)")
    parser.add_argument("--run", help="CLOU-48 Run ID")
    parser.add_argument("--cut", help="CLOU-48 message sequence or P004 before/after")
    parser.add_argument("--normalize", action="store_true", help="emit normalized v1 JSON for an export")
    args = parser.parse_args()
    try:
        if args.export:
            from continuation_preview_exports import load_export

            snapshot = load_export(args)
        else:
            if args.normalize or any((args.instance, args.project, args.run, args.cut)):
                parser.error("export options require --export")
            snapshot = json.loads(args.input.read_bytes())
        result = preview_continuation(snapshot)
        print(json.dumps(snapshot if args.normalize else result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        parser.exit(2, f"{parser.prog}: {args.input}: {exc}\n")


if __name__ == "__main__":
    main()
