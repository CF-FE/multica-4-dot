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


def read_index(folder, profile):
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


def inspect(issue, profile):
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
                policy_sha256=sha256(policy).hexdigest(), receipt_sha256=binding["receipt_sha256"],
                model_loaded=False, wav_written=False)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    key, = sys.argv[1:]
    config = json.loads(file(HERE/"role_scopes.json"))
    print(json.dumps(inspect(key, config["episodes"][key]), ensure_ascii=True))
