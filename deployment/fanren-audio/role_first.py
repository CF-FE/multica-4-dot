"""Frozen per-role first takes. A ticket cannot select or change a voice, budget or text."""
from hashlib import sha256
import json
from uuid import NAMESPACE_URL, uuid5


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_grant(config, issue, note):
    profile = config["episodes"][issue]
    require(note["author_type"] == "member" and note["author_id"] == profile["feedback"]["author_id"]
            and note["id"] == profile["grant"]["id"] and note["revision"] == 1, "untrusted grant")
    line, = [s for s in note["content"].splitlines() if s.startswith("FANREN-ROLE-FIRST/1 ")]
    groups = []
    for role, group in profile["groups"].items():
        require(group["authorization"] == "first_once", "no recording authority")
        reference = group["candidate"]["sha256"] if "candidate" in group else profile["selection"]["sha256"]
        groups.append(dict(scope_id=group["scope_id"], role=role, voice=group["voice"],
                           representative=group["representative"], reference_sha256=reference,
                           slots=list(group["targets"]), max_per_slot=1))
    expected = dict(workspace_id=config["workspace_id"], project_id=config["project_id"], owner_id=config["owner"],
                    issue_id=issue, episode=profile["episode"], text_version=profile["version"],
                    freeze_sha256=profile["freeze_sha256"], scope="audio.continuation-contract",
                    approval="first_once", groups=groups, independent_audio_only=True, automatic_topup=False)
    require(line.split(" ", 1)[1] == json.dumps(expected, sort_keys=True, ensure_ascii=False, separators=(",", ":")),
            "grant does not cover exactly the configured groups")


def binding(config, issue, slot):
    profile = config["episodes"][issue]
    role, = [k for k, g in profile["groups"].items() if slot in g["targets"]]
    group = profile["groups"][role]
    require(group["authorization"] == "first_once" and slot not in (group["first"], group["representative"]),
            "outside first-take scope")
    preset, seed = group["voice"].split("/")
    return dict(issue_id=issue, workspace_id=config["workspace_id"], project_id=config["project_id"],
                episode=profile["episode"], directory=profile["directory"], text_version=profile["version"],
                source_sha256=profile["source_sha256"], freeze_sha256=profile["freeze_sha256"],
                slot_id=slot, text_sha256=group["targets"][slot], character_id=role, preset=preset,
                seed=int(seed), units=group["units"][slot], scope_id=group["scope_id"],
                grant_id=profile["grant"]["id"], maximum_attempts=1,
                registration_id=str(uuid5(NAMESPACE_URL, issue+"/role-first/"+profile["freeze_sha256"]+"/"+slot)))


def ready_for_first(group, item):
    if item["occupied"] or not item["unresolved"] or item["claim"]["status"] not in ("unclaimed", "before_model"):
        return False
    # Supersede only the exact pre-contract states reviewed for this batch.
    prior = (item["native"], item["preset"], item["seed"])
    if group["voice"] == "Eric/6734":
        return prior == ("AWAITING_CONTRACT", None, None)
    return prior == ("AWAITING_FIRST_ADOPTION", "Ryan", 960901)


def digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

