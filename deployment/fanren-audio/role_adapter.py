"""Read-only joins from registered source -> native receipt -> live Win files -> role gates."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import importlib.util
from tempfile import TemporaryDirectory

from production_cycle.engine import require
from production_cycle.fanren import local_result, successor_id
from production_cycle.selection import pinned_comment, verified_receipt, reconcile
from production_cycle.transport import checked_json
from role_package import HERE, remote, package

POLICY = Path("/Users/ghy/work/github-ghy/fanren-work/workflows/pace/project-policy.json")
CONFIG = HERE/"role_scopes.json"


def scopes():
    raw = CONFIG.read_bytes()
    require(sha256(raw).hexdigest() == "9f384d3789adf29536072aabd562351bba2e7143491801a8ef0de7a265259c34", "role bindings changed")
    value = json.loads(raw)
    require(value["schema"] == "fanren.role-scopes.v1", "unsupported scope format")
    return value


def lookup(config, registration):
    matches = [(key, episode) for key, episode in config["episodes"].items()
               if episode["selection"]["registration_id"] == registration]
    require(len(matches) < 2, "ambiguous adoption")
    return matches[0] if matches else None


def native_evidence(root, cli, config, issue, profile):
    ws = config["workspace_id"]
    def read(*args):
        return checked_json([cli, "--workspace-id", ws, *args, "--output", "json"])
    card = read("issue", "get", issue)
    project = read("project", "get", config["project_id"])
    require(card["workspace_id"] == project["workspace_id"] == ws and card["id"] == issue
            and card["project_id"] == project["id"] == config["project_id"]
            and project["lead_id"] == config["owner"] and not project.get("archived_at")
            and not card.get("archived_at"), "issue, project or owner changed")
    binding = profile["selection"]
    cache = {}
    def thread(pin):
        if pin["id"] not in cache:
            notes = read("issue", "comment", "list", issue, "--thread", pin["id"], "--full")
            cache.update({n["id"]: n for n in notes})
        return pinned_comment(ws, issue, cache, pin)[1]
    require(binding["receipt"]["author_id"] == config["owner"], "unexpected adopter")
    thread(binding["receipt"])
    runs = read("issue", "runs", issue)
    source = binding["receipt"]
    require(any(r["id"] == source["run_id"] and r["agent_id"] == config["owner"]
                and r["workspace_id"] == ws and r["issue_id"] == issue
                and r["trigger_comment_id"] == source["parent_id"] and r["status"] == "completed"
                for r in runs), "original owner Run not verified")
    def download(identifier):
        with TemporaryDirectory() as temp:
            meta = checked_json([cli, "--workspace-id", ws, "attachment", "download", identifier, "-o", temp])
            path, = Path(temp).resolve().iterdir()
            require(meta["id"] == identifier and path.resolve() == path and path.is_file()
                    and path.stat().st_size <= 2_000_000, "invalid receipt download")
            return path.read_bytes()
    verified_receipt(ws, issue, cache, binding, download)
    thread(profile["feedback"])
    for group in profile["groups"].values():
        thread(group["review"])
        if "adoption" in group:
            own = thread(group["adoption"])
            require(own["author_id"] == config["owner"], "foreign representative receipt")
        if "approval" in group:
            authority = thread(group["approval"])
            require(authority["author_type"] == "member"
                    and authority["author_id"] == profile["feedback"]["author_id"]
                    and authority["id"] != profile["feedback"]["id"], "no distinct group approval")
            review = thread(group["verification"])
            require(review["author_type"] == "agent" and review["author_id"] != config["owner"],
                    "independent review required")
            validate_attestations(group, authority, review)
    if "grant" in profile:
        from role_first import check_grant, check_retake
        check_grant(config, issue, thread(profile["grant"]))
        if "retake" in profile:
            check_retake(config, issue, thread(profile["retake"]["grant"]))
        if "segments" in profile:
            from role_first import check_segments
            check_segments(config, issue, thread(profile["segments"]["grant"]))
        require(card["assignee_id"] == config["owner"] and card["status_category"] not in ("closed","done","cancelled")
                and all(r["closed"] or r["via"] == "stage" for r in card["blocked_by"]), "new blocker or owner changed")
    return [r["identifier"] for r in card.get("blocked_by", []) if not r["closed"]]


def validate_attestations(group, authority, review):
    # These are separate host-pinned native facts, never free-text hints or a job grant.
    for note, kind, expected in [
            (authority, "representative", dict(review=review["id"])),
            (review, "verification", group["checks"])]:
        line, = [s for s in note["content"].splitlines() if s.startswith("FANREN-ROLE/1 ")]
        require(json.loads(line.split(" ", 1)[1]) == dict(kind=kind, scope_id=group["scope_id"], **expected),
                "representative evidence covers a different scope")


def validate_site(site, config, issue, binding):
    facts = site["facts"]
    require(site["task_id"] == issue and site["project_id"] == config["project_id"]
            and site["workspace_id"] == config["workspace_id"] and site["scene"] == "audio.targeted-rework"
            and site["unit_id"] == binding["unit_id"] and site["target_version"] == binding["artifact_version"]
            and facts["transcript_sha256"] == binding["transcript_sha256"]
            and facts["transcript_revision"] == binding["transcript_revision"]
            and sha256(facts["line_text"].encode()).hexdigest() == binding["line_sha256"]
            and facts["segment_id"] == "P" + binding["slot"][1:4], "wrong source registration")
    voice, seed = config["episodes"][issue]["groups"][binding["role"]]["voice"].split("/")
    require(facts["voice_reference"].startswith(f"{binding['role']}/{voice}/Chinese/seed={seed}/"),
            "voice binding differs")


def group_result(issue, profile, role, live, blockers, config=None):
    """Never expand native rights. All parameters come from the host's immutable binding."""
    # The registrar can have a historical audio_pace module in sys.modules.
    pace = HERE/"pace/audio_pace.py"
    if not pace.exists() and HERE.parent.name == "deployment":
        pace = HERE.parents[2]/"fanren-work/scripts/audio_pace.py"
    spec = importlib.util.spec_from_file_location("role_pace", pace)
    rules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)
    group = profile["groups"][role]
    binding = profile["selection"]
    targets, rep, first = group["targets"], group["representative"], group["first"]
    require(group["units"].keys() == targets.keys() and targets and rep != first and not {rep, first} & targets.keys()
            and live["targets"].keys() == targets.keys(), "ambiguous target set")
    raw, edited = live["raw"], live["edited"]
    selected = edited or raw
    chosen = live["adopted"] == selected["artifact_sha256"]
    identity = dict(issue_id=issue, episode=profile["episode"], freeze=profile["freeze_sha256"],
                    text_version=profile["version"], source=profile["source_sha256"], first=first,
                    raw=raw["artifact_sha256"],
                    role=role, representative=rep, voice=group["voice"], targets=targets,
                    artifact=selected["artifact_sha256"])
    scope_id = sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    voice = role+"/"+group["voice"]
    sid_voice = role+"/"+live["voice"]
    plan = [dict(group=role, slot_id=rep, frozen_units=raw["frozen_units"],
                 representative_candidate=True, voice_binding=sid_voice)]
    reasons = []
    once = group["authorization"] == "first_once"
    reference_only = once and "candidate" in group
    if not chosen and not reference_only:
        reasons.append("candidate_not_adopted")
    if sid_voice != voice:
        reasons.append("voice_parameters_differ")
    if not reference_only and "candidate" in group and raw["effective_frames"] > group["candidate"]["maximum_frames"]:
        reasons.append("special_target_not_met")
    if selected["status"] != "meets_minimum":
        reasons.append("below_current_minimum")
    if group["authorization"] == "prepare_only":
        reasons.append("recording_on_hold")
    if blockers and (not once or set(blockers) - set(profile["stage_exceptions"])):
        reasons.append("stage_dependency")
    ready = []
    for slot, item in live["targets"].items():
        plan.append(dict(group=role, slot_id=slot, voice_binding=voice, frozen_units=group["units"][slot]))
        if once:
            from role_first import ready_for_take
            if ready_for_take(profile, group, slot, item):
                ready.append(slot)
        elif item["native"] == "READY" and not item["occupied"] and item["unresolved"]:
            require(f"{item['preset']}/{item['seed']}" == group["voice"], "native voice differs")
            ready.append(slot)
    active_targets = set(targets)
    if once and "retake" in profile:
        active_targets.intersection_update(profile["retake"]["sources"])
    if not ready or set(ready) != active_targets:
        reasons.append("native_gate_closed")
    if rep == binding["slot"]:
        version, adoption = binding["version"], binding["receipt"]["id"]
    else:
        version = group["candidate"]["version"]
        adoption = group.get("adoption", {}).get("id")
    receipt = dict(raw=raw, edited=edited, adopted_sha256=live["adopted"], voice_binding=sid_voice,
                   adopted_version=version, adoption_ref=adoption)
    release = dict(first_slot_id=first, slot_id=rep, target_slot_ids=list(targets), voice_binding=voice,
                   version=version, raw_sha256=raw["artifact_sha256"],
                   artifact_sha256=selected["artifact_sha256"], adoption_ref=adoption)
    if once:
        require(config and group["scope_id"] == scope_id and profile["grant"]["id"] != profile["feedback"]["id"]
                and (reference_only or chosen and adoption), "first authorization drift")
        scope = dict(issue_id=issue, project_id=config["project_id"], owner_id=config["owner"],
                     text_version=profile["version"], scene="audio.continuation-contract")
        for row in plan:
            row["continuation_scope"] = scope
        release.update(mode="approved_reference", scope=scope, maximum_attempts=1, authorization_status="approved",
                       reference_use="reference_only" if reference_only else "adopted",
                       authority_ref=profile.get("retake", profile)["grant"]["id"], owner_ref=binding["receipt"]["id"],
                       review=dict(reference=profile["feedback"]["id"], overall="accepted",
                                   artifact_sha256=selected["artifact_sha256"], version=version))
        if reference_only:
            release["reference_ref"] = group["review"]["id"]
            receipt.update(reference_version=version, reference_sha256=selected["artifact_sha256"],
                           reference_ref=release["reference_ref"])
    elif "approval" in group:
        require(group["scope_id"] == scope_id and group["authorization"] in ("prepare_only", "reviewed")
                and group["approval"]["id"] != profile["feedback"]["id"] and chosen and adoption,
                "unmatched group evidence")
        checks = group["checks"]
        count = checks["spoken_units"]
        require(checks["artifact_sha256"] == selected["artifact_sha256"] and checks["version"] == version
                and type(count) is int and count > 0, "unverified count or version")
        if count == selected["frozen_units"] and checks["words"] == "verified":
            receipt["edited" if edited else "raw"] = dict(selected, count_basis="verified_performance")
        elif count != selected["frozen_units"]:
            reasons.append("spoken_count_mismatch")
        release.update(authority_ref=group["approval"]["id"],
                       review=dict(group["checks"], reference=group["verification"]["id"]))
    else:
        require(group["authorization"] == "prepare_only", "unbound authorization")
        reasons.append("explicit_representative_review_pending")
    decision = rules.eligible_slots(plan, ready, {role:first}, {rep:receipt}, representatives={role:rep},
                              standard=raw["standard"], representative_releases={role:release})
    gate = decision["groups"][role]
    if gate["status"] not in ("representative_pass", "edited_representative_pass", "approved_reference_pass"):
        reasons.append(gate["status"])
    eligible = [] if set(reasons) - {"native_gate_closed"} else decision["eligible_slot_ids"]
    if once and "segments" in profile and not (set(reasons) - {"native_gate_closed"}):
        eligible = [key for item in live["targets"].values() if item["unresolved"] and not item["occupied"]
                    for key in item.get("segments", {}) if ready_for_take(profile,group,key,item)]
        if eligible and "native_gate_closed" in reasons:
            reasons.remove("native_gate_closed")
    return dict(scope_id=scope_id, role=role, first=first, representative=rep, voice=voice,
                representative_voice=sid_voice, selected_sha256=selected["artifact_sha256"],
                adopted_sha256=live["adopted"], candidate_adopted=chosen,
                speed_bps=selected["actual_ratio_bps"], count_basis=selected["count_basis"],
                human_feedback="overall_ok", review_comment=group["review"]["id"],
                representative_gate=gate, holds=reasons, targets=live["targets"],
                eligible_slot_ids=eligible, recording_authorized=once and bool(eligible))


def inspect(root, cli, config, issue):
    profile = config["episodes"][issue]
    binding = profile["selection"]
    reg = binding["registration_id"]
    bridge = json.loads((root/"audio-speed-bridge/audio-speed-bridge.json").read_bytes())
    policy = json.loads((root/"pilot.json").read_bytes())
    require(bridge["owner_id"] == policy["lead_id"] == config["owner"] and
            all(bridge[k] == policy[k] == config[k] for k in ("workspace_id", "project_id")), "host binding drift")
    with sqlite3.connect((root/"source.sqlite3").as_uri()+"?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        row = db.execute("SELECT snapshot FROM fanren_outcome_units WHERE id=?", (reg,)).fetchone()
        require(row, "missing registration")
        validate_site(json.loads(row[0]), config, issue, binding)
        historical = local_result(db, reg, policy)
        successor = successor_id(db, reg)
    blockers = native_evidence(root, cli, config, issue, profile)
    observed = remote(bridge, issue)
    require(observed["issue_id"] == issue and observed["freeze_sha256"] == profile["freeze_sha256"]
            and observed["groups"].keys() == profile["groups"].keys()
            and observed["model_loaded"] is False and observed["wav_written"] is False
            and observed["policy_sha256"] == sha256(POLICY.read_bytes()).hexdigest(), "Win scope or policy drift")
    source = observed["groups"][binding["role"]]
    decision = reconcile(binding, dict(observed, raw_sha256=source["raw"]["artifact_sha256"],
                                        artifact_sha256=source["edited"]["artifact_sha256"], adopted=source["adopted"]))
    groups = [group_result(issue, profile, role, facts, blockers, config) for role, facts in observed["groups"].items()]
    slots = [key for group in groups for key in group["targets"]]
    require(len(set(slots)) == len(slots), "overlapping role scopes")
    if historical["pending"] or successor:
        decision["status"] = "reconcile"
        for group in groups:
            group["eligible_slot_ids"] = []
            group["recording_authorized"] = False
            group["holds"].append("reconcile_registration")
    return dict(decision, issue=issue, original_result=historical["result"], successor=successor,
                pending=historical["pending"], blocked_by=blockers, groups=groups, reader=package()[0],
                assembly_count=observed["assembly_count"], assembly_gaps=observed["assembly_gaps"],
                feedback=profile["feedback"]["id"], recording_authorized=any(g["recording_authorized"] for g in groups))


def selected(host, registration):
    config = scopes()
    hit = lookup(config, registration)
    if hit is None:
        # Older aliases and unexecuted descendants must not re-open a selected slot.
        issue = getattr(host, "issue", None)
        if issue not in config["episodes"]:
            return None
        episode = config["episodes"][issue]
        unit = host.site.unit_id
        if unit == episode["selection"]["unit_id"]:
            return dict(status="reconcile", reason="same_slot_has_selection",
                        registration_id=registration, source=episode["selection"]["registration_id"])
        for group in episode["groups"].values():
            if any(unit == episode["episode"]+":P"+slot[1:4] for slot in group["targets"]):
                return dict(status="reconcile", reason="role_scope_held", registration_id=registration)
        return None
    issue, _ = hit
    require(issue == host.issue, "foreign adoption")
    try:
        return inspect(host.root, host.cli, config, issue)
    except (KeyError, ValueError, OSError, TypeError, subprocess.SubprocessError) as exc:
        return dict(status="reconcile", registration_id=registration, reason="adoption_unconfirmed",
                    detail=str(exc)[:220] if isinstance(exc, ValueError) else type(exc).__name__)


def main(root, key):
    config = scopes()
    result = inspect(root, os.environ.get("MULTICA_CLI_PATH") or "multica", config, key)
    print(json.dumps(result, ensure_ascii=False))
