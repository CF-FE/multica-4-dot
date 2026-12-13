"""Strict receipt normalization and additive internal audio-index planning. No I/O."""
from hashlib import sha256
import io
import json
from uuid import UUID
import wave
from zipfile import ZipFile


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2)+"\n").encode()


def unique(rows, key):
    result = {row[key]:row for row in rows}
    require(len(result) == len(rows), "ambiguous selection")
    return result


def parse(data):
    def fields(pairs):
        require(len(dict(pairs)) == len(pairs), "duplicate field")
        return dict(pairs)
    return json.loads(data, object_pairs_hook=fields)


def receipt(config, issue, choice, signed, confirmation):
    profile = config["episodes"][issue]
    require(choice["scope"] == "internal_assembly_only" and choice["project_id"] == config["project_id"]
            and choice["workspace_id"] == config["workspace_id"] and choice["issue_id"] == issue
            and signed["confirmation"] == confirmation and str(UUID(confirmation)) == confirmation, "foreign selection")
    if "selection" in signed:
        require(signed["selection"] == choice and signed["agent"] == config["owner"]
                and signed["freeze"] == profile["freeze_sha256"], "wrong owner or selection")
        rows = signed["items"]
        index, count, total = (signed[k] for k in ("formal_index","formal_count","signed_count"))
    else:
        require(all(signed[k] == v for k,v in choice.items()) and signed["owner_id"] == config["owner"]
                and signed["episode"] == profile["episode"]+" "+profile["version"], "receipt scope mismatch")
        rows = signed["receipts"]
        index, count, total = (signed[k] for k in ("base_index_sha256","indexed","signed"))
    slots = unique(rows, "slot")
    require(slots and {k:v["sha256"] for k,v in slots.items()} == choice["selections"]
            and type(count) is int and type(total) is int and total == count+len(slots), "receipt coverage differs")
    return index, count, slots


def selected_audio(package, choice, *, reviewed=None):
    require(digest(package) == choice["review_package_sha256"], "review package differs")
    with ZipFile(io.BytesIO(package)) as archive:
        require(len(set(archive.namelist())) == len(archive.namelist()) and
                sum(f.file_size for f in archive.infolist()) <= 128_000_000, "ambiguous or excessive package")
        if reviewed is not None:
            require(("cuts.json" in archive.namelist()) == reviewed, "cut plan and review must travel together")
        manifest = parse(archive.read("manifest.json"))
        rows = unique(manifest["items"], "slot")
        require(manifest["scope"] == "internal_listening_review_only", "not a review batch")
        result = {}
        for key, expected in choice["selections"].items():
            item = rows[key]
            require(item["review_sha256"] == expected and not item.get("hold")
                    and item["status"] not in ("technical_hold","below_floor"), "quarantined or different take")
            raw = archive.read("review/"+key+".wav")
            require(digest(raw) == expected, "wrong review WAV")
            result[key] = raw
        return result, rows


def validate_wav(data, selected):
    require(digest(data) == selected["sha256"], "WAV digest differs")
    with wave.open(io.BytesIO(data), "rb") as wav:
        require(wav.getparams()[:3] == (1,2,24000) and wav.getcomptype() == "NONE"
                and type(selected["frames"]) is int and wav.getnframes() == selected["frames"] > 0,
                "invalid audio format or frames")
        pcm = wav.readframes(wav.getnframes()+1)
        require(len(pcm) == selected["frames"]*2, "incomplete PCM")
        return pcm


def verify_repair(pin, proof, key, original, package, candidate_pcm, signed=None):
    """Only the reviewed deletion-only copy may enter the internal index. Keep the source held."""
    if signed and "repair_review" in signed:
        review = proof.get("repair_review")
        require(review and review["id"] == signed["repair_review"] and review["author_type"] == "agent"
                and review["author_id"] != proof["owner_id"], "missing independent repair review")
        facts = proof.get("derivation")
        require(facts and facts["result"] == "verified_derivation", "missing derivation")
        pin = dict(facts, review=review, confirmation=signed["confirmation"])
    require(pin and proof.get("repair_review") == pin["review"] and proof["confirmation"] == pin["confirmation"]
            and proof["choice"]["selections"] == {key:pin["review_sha256"]} and key == pin["slot"]
            and digest(package) == pin["package_sha256"] and original["wav_sha256"] == pin["source_sha256"]
            and pin["source_sha256"] != pin["review_sha256"]
            and ((original["disposition"] == "quality_hold" and original["integrity"]["status"] == "technical_hold")
                 or (original["disposition"] != "quality_hold"
                     and original["integrity"]["status"] in ("verified","awaiting_evidence"))),
            "source technical defect; require separate repair review")
    with ZipFile(io.BytesIO(package)) as archive:
        report = parse(archive.read("cuts.json"))
        source = validate_wav(archive.read("source/"+key+".wav"),
                              dict(sha256=pin["source_sha256"], frames=original["integrity"]["audio"]["frames"]))
    require(report["source_sha256"] == pin["source_sha256"] and report["cuts"]
            and report.get("candidate_sha256",pin["review_sha256"]) == pin["review_sha256"]
            and report.get("sample_rate_hz",24000) == 24000, "wrong repair source")
    retained = bytearray()
    cursor = 0
    for cut in report["cuts"]:
        if "start_frame" in cut:
            require("start" not in cut and "end" not in cut, "ambiguous cut")
            start, end = cut["start_frame"], cut["end_frame_exclusive"]
        else:
            start, end = cut["start"], cut["end"]
        require(type(start) is type(end) is int and cursor < start < end <= len(source)//2, "invalid cut range")
        retained.extend(source[2*cursor:2*start])
        require(type(cut["join_frame"]) is int and cut["join_frame"]*2 == len(retained), "cut join drift")
        cursor = end
    retained.extend(source[2*cursor:])
    require(retained == candidate_pcm, "repair did not preserve the remaining samples")


def merge(index, added):
    gaps = unique(index["unresolved"], "source_slot")
    prior = [row["source_slot"]["id"] for row in index["pieces"]]
    require(added and added.keys() <= gaps.keys() and len(set(prior)) == len(prior)
            and set(prior).isdisjoint(gaps), "conflicting or missing gap")
    pieces = sorted([*index["pieces"],*added.values()],
                    key=lambda row:(row["source_slot"]["turn"],row["source_slot"]["start"]))
    ends = {}
    for item in pieces:
        slot = item["source_slot"]
        turn, start, end = slot["turn"], slot["start"], slot["end"]
        require(slot["id"] == f"T{turn}_{start:03}_{end:03}" and ends.get(turn,0) <= start < end,
                "overlapping text or mislabeled slot")
        ends[turn] = end
    require(all(key == item["source_slot"]["id"] for key,item in added.items()), "slot moved")
    return dict(index, pieces=pieces, unresolved=[v for k,v in gaps.items() if k not in added])

