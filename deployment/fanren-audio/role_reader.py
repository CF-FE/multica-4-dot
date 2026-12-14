"""Read the installed episode's native cast state and adopted files. No write commands."""
from hashlib import sha256
import json
from pathlib import Path
import stat
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = Path("D:/fanren-workspace")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def file(path, digest=None):
    require(path.is_absolute() and path.resolve() == path and path.is_relative_to(ROOT)
            and not any(p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        for p in (path, *path.parents)), "linked or foreign evidence")
    raw = path.read_bytes()
    if digest:
        require(sha256(raw).hexdigest() == digest, f"changed evidence: {path.name}")
    return raw


def check(path, expected, command):
    file(path, expected)
    proc = subprocess.run([sys.executable, "-IB", "-X", "utf8", str(path), command],
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=65, check=True)
    return json.loads(proc.stdout)


def read_base(folder, profile):
    binding = profile["selection"]
    if "assembly" in binding:
        index = check(folder/binding["assembly"], binding["assembly_sha256"], "assembly-plan")["audio_index"]
        location = folder/binding["batch"]/"adoption.json"
    else:
        path = folder/binding["index"]
        latest = int(path.parent.name.rsplit("-", 1)[-1])
        prefix = path.parent.name.rsplit("-", 1)[0]+"-"
        require(not any(v.is_dir() and v.name.removeprefix(prefix).isdigit() and
                        int(v.name.removeprefix(prefix)) > latest and (v/"audio-index.json").exists()
                        and not (v/"role-selection.json").is_file()
                        for v in folder.glob(prefix+"*")), "newer assembly index; reconcile")
        index = json.loads(file(path, binding["index_sha256"]))
        location = path.parent/binding["receipt_file"]
    digest = binding["receipt_sha256"]
    receipt = json.loads(file(location, digest))
    if "batch" in binding:
        selected = receipt["selections"][binding["slot"]]
        require(receipt["schema"] == "internal-selection.v1" and selected["sha256"] == binding["sha256"]
                and selected["version"] == binding["version"]
                and selected["source_sha256"] == binding["raw_sha256"], "batch selection mismatch")
    else:
        require(receipt["scope"] == "internal_assembly_only"
                and receipt["registration"] == binding["registration_id"]
                and receipt["wav_sha256"] == binding["sha256"]
                and receipt["source_sha256"] == binding["raw_sha256"], "selection receipt mismatch")
    return index


def read_index(folder, profile):
    from win_assembly import current
    return current(folder, profile, read_base(folder, profile))[0]


def original(binding, profile, piece, issue):
    reg, sid = binding["registration_id"], binding["slot"]
    folder = ROOT/"audio-speed-state"/reg/f"r{binding['revision']}"/sid
    raw = folder/(sid+".wav")
    file(raw, binding["raw_sha256"])
    req = json.loads(file(folder/"request.json", piece["request_sha256"]))
    run = json.loads(file(folder/"run.json", binding["terminal_sha256"]))
    action = f"{reg}/r{binding['revision']}/{sid}/generate_custom_voice/1"
    job = run["job"]
    require(req["issue_id"] == issue and req["source_slot"] == piece["source_slot"]
            and req["episode"] == profile["episode"] and req["text_version"] == profile["version"]
            and req["source_sha256"] == profile["source_sha256"] and req["freeze_sha256"] == profile["freeze_sha256"]
            and req["api_action"] == piece["api_action"] == run["api_action"] == action
            and req["run_id"] == run["run_id"] == piece["run_id"] and run["request_sha256"] == piece["request_sha256"]
            and job["pid"] == binding["job"] and job["actual_exit_code"] == 0 and job["own_job_active_processes_after"] == 0
            and req["identity_note"] == binding["role"]
            and f"{req['preset']}/{req['seed']}" == profile["groups"][binding["role"]]["voice"]
            and req["preset"] == piece["voice"], "original Job mismatch")
    return raw, job["pid"]


def measure(path, digest, units, detector, minimum, verified=None):
    from audio_pace import measure_wav
    file(path, digest)
    detectors = {"sample_peak": dict(kind="sample_peak", threshold_pcm16="327.68"),
                 "frame_rms": dict(kind="frame_rms", threshold_pcm16="184", window_ms=10)}
    standard = dict(unit="han_character", reference_id="C001 Hanli contract v2", reference_units=47,
                    reference_effective_frames=262800, reference_sample_rate_hz=24000,
                    minimum_ratio_bps=minimum, detector=detectors[detector])
    measurement = measure_wav(path, standard=standard, frozen_units=units, verified_units=verified)
    require(measurement["artifact_sha256"] == digest and measurement["sample_rate_hz"] == 24000,
            "measured bytes drift")
    return measurement


def selected_result(item, claim):
    """Keep raw quality evidence separate from the signed, possibly edited, take."""
    choice = item["adoption"]
    require(claim["status"] == "complete" and claim["job_id"] == item["api_action"]
            and item["request_sha256"] == claim["request_sha256"] and item["run_id"] == claim["run_id"]
            and choice["registration_id"] == claim["registration_id"]
            and choice["source_sha256"] == claim["wav_sha256"] and choice["scope"] == "internal_assembly_only",
            "selection does not match original claim")
    return dict(claim, source_disposition=claim["disposition"], disposition="adopted_internal",
                selection=dict(sha256=item["sha256"], path=item["path"], frames=item["frames"],
                               receipt=choice["owner_comment"], confirmation=choice["confirmation"],
                               scope=choice["scope"]))


def inspect(issue, profile, config):
    folder = ROOT/profile["directory"]
    native = check(folder/"tools/continue_episode.py", profile["native_sha256"], "check")
    require(not native["model_loaded"] and not native["wav_written"], "unexpected native action")
    index = read_index(folder, profile)
    for item in (native, index):
        require((item["issue_id"], item["episode"], item["text_version"], item["source_sha256"],
                 item["freeze_sha256"]) == (issue, profile["episode"], profile["version"],
                                             profile["source_sha256"], profile["freeze_sha256"]),
                "foreign episode or changed freeze")
    policy = file(ROOT/"audio-speed-runtime/pace-v1/project-policy.json")
    minimum = json.loads(policy)["minimum_ratio_bps"]
    pieces = {p["source_slot"]["id"]: p for p in index["pieces"]}
    gaps = {g["source_slot"]: g for g in index["unresolved"]}
    require(len(pieces) == len(index["pieces"]) and len(gaps) == len(index["unresolved"])
            and not pieces.keys() & gaps.keys(), "ambiguous native index")
    binding = profile["selection"]
    chosen = pieces[binding["slot"]]
    require(chosen["sha256"] == binding["sha256"]
            and chosen["source_slot"]["sha256"] == binding["line_sha256"], "adopted artifact changed")
    raw_path, pid = original(binding, profile, chosen, issue)
    groups = {}
    for role, group in profile["groups"].items():
        targets = {}
        for slot, text_hash in group["targets"].items():
            row = native["cast"][slot[1:4]]
            source = row["source_slot"]
            require(source["id"] == slot and source["sha256"] == text_hash and row["character_id"] == role,
                    "target role or text changed")
            targets[slot] = dict(native=row["state"], preset=row.get("preset"), seed=row.get("seed"),
                                 occupied=slot in pieces, unresolved=slot in gaps)
            if group["authorization"] == "first_once":
                from role_first import binding as freeze_slot, verify_source
                from role_cast import observe
                previous = profile.get("retake", {}).get("sources", {}).get(slot)
                if previous:
                    first = observe(freeze_slot(config, issue, slot, first=True))
                    verify_source(first, previous)
                    targets[slot]["first_claim"] = first
                claim = observe(freeze_slot(config, issue, slot))
                if slot in pieces:
                    claim = selected_result(pieces[slot],claim)
                targets[slot]["claim"] = claim
                if slot in profile.get("segments", {}).get("sources", {}):
                    targets[slot]["segments"] = {
                        key: observe(freeze_slot(config, issue, key))
                        for key, part in profile["segments"]["parts"].items() if part["parent"] == slot}
        sid = group["representative"]
        rep = pieces[sid]
        require(native["cast"][sid[1:4]]["character_id"] == role and group["first"] in pieces
                and native["cast"][group["first"][1:4]]["character_id"] == role, "wrong role anchors")
        file(Path(rep["path"]), rep["sha256"])
        if sid == binding["slot"]:
            raw, selected = raw_path, Path(rep["path"])
            raw_hash, selected_hash = binding["raw_sha256"], rep["sha256"]
            voice, units = group["voice"], binding["units"]
        else:
            candidate = group["candidate"]
            raw = selected = folder/candidate["path"]
            raw_hash = selected_hash = candidate["sha256"]
            voice, units = candidate["voice"], candidate["units"]
            request = json.loads(file(raw.parent/"request.json"))
            require(request["source_slot"] == rep["source_slot"] and request["issue_id"] == issue
                    and request["source_sha256"] == profile["source_sha256"]
                    and request["freeze_sha256"] == profile["freeze_sha256"]
                    and request["identity_note"] == role
                    and f"{request['preset']}/{request['seed']}" == voice, "candidate binding changed")
        measurement = measure(raw, raw_hash, units, profile["detector"], minimum)
        derived = measure(selected, selected_hash, units, profile["detector"], minimum) if raw != selected else None
        groups[role] = dict(targets=targets, adopted=rep["sha256"], voice=voice, raw=measurement, edited=derived)
    return dict(issue_id=issue, freeze_sha256=profile["freeze_sha256"], groups=groups, source_job=pid,
                assembly_count=len(pieces), assembly_gaps=sorted(gaps),
                policy_sha256=sha256(policy).hexdigest(), receipt_sha256=binding["receipt_sha256"],
                model_loaded=False, wav_written=False)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    key, = sys.argv[1:]
    config = json.loads(file(HERE/"role_scopes.json"))
    print(json.dumps(inspect(key, config["episodes"][key], config), ensure_ascii=True))
