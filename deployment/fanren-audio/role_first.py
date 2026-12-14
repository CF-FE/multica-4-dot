"""Frozen role takes. A ticket cannot select or change a voice, budget or text."""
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


def check_retake(config, issue, note):
    profile = config["episodes"][issue]
    retake = profile["retake"]
    require(note["author_type"] == "member" and note["author_id"] == profile["grant"]["author_id"]
            and note["id"] == retake["grant"]["id"] and note["revision"] == 1
            and note["id"] > profile["grant"]["id"], "untrusted retake grant")
    line, = [s for s in note["content"].splitlines() if s.startswith("FANREN-ROLE-RETAKE/1 ")]
    voices = set()
    for slot in retake["sources"]:
        target = binding(config, issue, slot)
        voices.add(f'{target["preset"]}/{target["seed"]}')
    voice, = voices
    expected = dict(workspace_id=config["workspace_id"], project_id=config["project_id"], issue_id=issue,
                    owner_id=config["owner"], first_grant=profile["grant"]["id"], freeze_sha256=profile["freeze_sha256"],
                    sources=retake["sources"], maximum_attempts_per_slot=1, automatic_topup=False, voice=voice)
    require(line.split(" ", 1)[1] == json.dumps(expected, sort_keys=True, separators=(",", ":")),
            "retake grant does not match the frozen sources")


def check_segments(config, issue, note):
    p = config["episodes"][issue]
    batch = p["segments"]
    require(note["author_type"] == "member" and note["author_id"] == p["grant"]["author_id"]
            and note["id"] == batch["grant"]["id"] and note["revision"] == 1, "untrusted segment grant")
    line, = [s for s in note["content"].splitlines() if s.startswith("FANREN-ROLE-SEGMENTS/1 ")]
    parents = {part["parent"] for part in batch["parts"].values()}
    require(parents == batch["sources"].keys() and parents <= p["retake"]["sources"].keys(),
            "unbound segment source")
    voices = set()
    for parent in parents:
        old = binding(config, issue, parent)
        require(old["registration_id"] == batch["sources"][parent]["registration_id"], "different retake")
        voices.add(f'{old["preset"]}/{old["seed"]}')
        cursor = 0
        for key, part in sorted(batch["parts"].items()):
            if part["parent"] != parent:
                continue
            turn, start, end = key.split("_")
            require(turn == parent[:4] and int(start) == cursor < int(end) and key != parent,
                    "overlap or gap in frozen turn")
            cursor = int(end)
        require(cursor == int(parent.split("_")[2]), "incomplete frozen turn")
    voice, = voices
    expected = dict(workspace_id=config["workspace_id"],project_id=config["project_id"],issue_id=issue,
                    owner_id=config["owner"],freeze_sha256=p["freeze_sha256"],retake=p["retake"]["grant"]["id"],
                    voice=voice,sources=batch["sources"],parts=batch["parts"],maximum_attempts_per_segment=1,
                    automatic_topup=False)
    require(line.split(" ",1)[1] == json.dumps(expected,sort_keys=True,separators=(",",":")), "segment grant drift")


def binding(config, issue, slot, *, first=False):
    profile = config["episodes"][issue]
    part = profile.get("segments", {}).get("parts", {}).get(slot)
    if part:
        require(not first and part["parent"] in profile["retake"]["sources"], "invalid segment parent")
        original = binding(config, issue, part["parent"])
        return dict(original, slot_id=slot, text_sha256=part["text_sha256"], units=part["units"],
                    grant_id=profile["segments"]["grant"]["id"],
                    registration_id=str(uuid5(NAMESPACE_URL, original["registration_id"]+"/segment/"+slot)))
    role, = [k for k, g in profile["groups"].items() if slot in g["targets"]]
    group = profile["groups"][role]
    require(group["authorization"] == "first_once" and slot not in (group["first"], group["representative"]),
            "outside first-take scope")
    preset, seed = group["voice"].split("/")
    registration = str(uuid5(NAMESPACE_URL, issue+"/role-first/"+profile["freeze_sha256"]+"/"+slot))
    grant = profile["grant"]
    retake = profile.get("retake")
    if not first and retake and slot in retake["sources"]:
        require(retake["sources"][slot]["registration_id"] == registration, "foreign first take")
        grant = retake["grant"]
        # A new Run, grant reissue or release must never reopen this one attempt.
        registration = str(uuid5(NAMESPACE_URL, registration+"/retake/1"))
    return dict(issue_id=issue, workspace_id=config["workspace_id"], project_id=config["project_id"],
                episode=profile["episode"], directory=profile["directory"], text_version=profile["version"],
                source_sha256=profile["source_sha256"], freeze_sha256=profile["freeze_sha256"],
                slot_id=slot, text_sha256=group["targets"][slot], character_id=role, preset=preset,
                seed=int(seed), units=group["units"][slot], scope_id=group["scope_id"],
                grant_id=grant["id"], maximum_attempts=1, registration_id=registration)


def verify_source(claim, source):
    require(set(source) == {"registration_id", "wav_sha256", "request_sha256", "terminal_sha256"}
            and all(claim[k] == v for k, v in source.items()) and claim["status"] == "complete"
            and claim["job"]["actual_exit_code"] == claim["job"]["own_job_active_processes_after"] == 0
            and claim["disposition"] == "quality_hold" and claim["integrity"]["status"] == "technical_hold",
            "retake requires the exact completed, quarantined first take")


def ready_for_take(profile, group, slot, item):
    part = profile.get("segments", {}).get("parts", {}).get(slot)
    if part:
        verify_source(item["claim"], profile["segments"]["sources"][part["parent"]])
        return ready_for_first(group, dict(item,claim=item["segments"][slot]))
    if "retake" in profile:
        source = profile["retake"]["sources"].get(slot)
        if not source or item["claim"]["status"] != "unclaimed":
            return False
        verify_source(item["first_claim"], source)
    return ready_for_first(group, item)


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

