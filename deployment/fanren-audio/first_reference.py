"""Read-only fixed-reference adapter. No approval issuance or model calls."""
import math
import re
import struct

from first_episode import asset, canonical, digest, load, require
from managed_voice import BASE_OPTIONS, SAMPLE_KEYS, check_base_generation

REBUILT = "fanren.base-recipe/v1"


def reconstruction(base, doc):
    """A separately reviewed replacement. Never infer this branch from missing history."""
    pin = base["reconstruction"]
    require(isinstance(pin, dict) and set(pin) == {"revision", "basis_sha256"}
            and isinstance(pin["revision"], str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", pin["revision"])
            and isinstance(pin["basis_sha256"], str)
            and re.fullmatch("[a-f0-9]{64}", pin["basis_sha256"])
            and pin["basis_sha256"] not in (base["contract_sha"], base["wav_sha"], base["text_sha"]),
            "invalid reconstruction source")
    require(set(doc) == {"schema", "canonical_id", "selected_voice", "reconstruction", "seed"}
            and doc["schema"] == REBUILT and doc["reconstruction"] == pin,
            "wrong reconstructed recipe or revision")
    voice = doc["selected_voice"]
    require(set(voice) == {"model", "revision", "mode", "reference", "clone_prompt_creation", "generation_call"}
            and set(voice["reference"]) == {"text", "sha256"}
            and set(voice["clone_prompt_creation"]) == {"ref_text"},
            "unexpected reconstructed fields")
    call = voice["generation_call"]
    check_base_generation(call)
    require(canonical(call) == canonical(base["generation"])
            and set(base["sampling"]) == set(SAMPLE_KEYS), "incomplete rebuilt generation")
    return doc["seed"], {}


def verify_material(base, original_bytes, wav_bytes):
    """Read only an explicitly supported source schema, never infer missing values."""
    if "custody" in base:
        return verify_custody(base,original_bytes,wav_bytes)
    require(digest(original_bytes) == base["original"]["sha256"] == base["contract_sha"]
            and digest(wav_bytes) == base["reference"]["sha256"] == base["wav_sha"],
            "fixed reference input drift")
    doc = load(original_bytes)
    voice = doc["selected_voice"]
    require(doc["canonical_id"] == base["character_id"] == base["role"]
            and voice["model"] == base["model"] and voice["revision"] == base["model_revision"]
            and voice["mode"] == "base_fixed_reference", "fixed reference identity")
    ref = voice["reference"]
    text = ref["text"]
    require(isinstance(text, str) and text.strip() and text == voice["clone_prompt_creation"]["ref_text"]
            and digest(text.encode()) == base["text_sha256"] == base["text_sha"]
            and ref["sha256"] == base["wav_sha"], "fixed reference text or audio")
    frames = base["frames"]
    require(type(frames) is int and frames > 0 and len(wav_bytes) == 44+frames*2,
            "fixed reference length")
    header = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36+frames*2, b"WAVE", b"fmt ",
                         16, 1, 1, 24000, 48000, 2, 16, b"data", frames*2)
    require(wav_bytes[:44] == header, "fixed reference PCM")
    if "reconstruction" in base:
        seed, defaults = reconstruction(base, doc)
    else:
        require(doc.get("schema") != REBUILT and "reconstruction" not in doc
                and isinstance(doc.get("replay_evidence"), dict), "original replay evidence required")
        replay = doc["replay_evidence"]
        seed = replay["seed_setting"]["question"]
        defaults = replay.get("effective_generation_defaults_merged", {})
    require(type(seed) is int and 0 <= seed < 2**32 and seed == base["seed"], "fixed seed")
    call = voice["generation_call"]
    require(type(call) is dict, "missing generation call")
    require(type(defaults) is dict, "malformed effective defaults")
    generation = base.get("generation", {})
    if "generation" in base:
        check_base_generation(generation)
        require(canonical({k: generation[k] for k in SAMPLE_KEYS}) == canonical(base["sampling"]),
                "sampling and generation differ")
    # Compare in both directions. An extended source cannot become a legacy profile.
    effective = {**defaults, **call}
    require(canonical({k: effective[k] for k in BASE_OPTIONS if k in effective}) ==
            canonical({k: generation[k] for k in BASE_OPTIONS if k in generation}),
            "fixed Base options changed")
    for key in SAMPLE_KEYS:
        value = call[key] if key in call else defaults[key]
        if key.endswith("top_k"):
            valid = type(value) is int and value > 0
        else:
            valid = type(value) in (int, float) and math.isfinite(value) and value > 0
            if key.endswith("top_p"):
                valid = valid and value <= 1
        require(valid and canonical(value) == canonical(base["sampling"][key]), "fixed sampling")
    for key in ("do_sample", "subtalker_dosample"):
        # New recipe and approval explicitly opt in. Reject a contrary historical setting.
        if key in call or key in defaults:
            require(call.get(key, defaults.get(key)) is True, "incompatible sampling mode")
    return text


def verify_custody(base, text, wav):
    """The original stays with its custodian. Only the exact local transcript and PCM may be consumed."""
    import first_division
    require(base["episode_scope"]["issue_id"]==first_division.ISSUE and base["approved"] is True
            and base["role"]==base["character_id"]=="C001" and base["purpose"]=="internal_episode"
            and base["turns"]==["P003","P007","P022","P025","P048","P055","P057"]
            and base["original"]["sha256"]==base["contract_sha"]=="f4e36e7e940be29fea13ee8c01810166d76eb6639eb6ab28391ddee76c44f003"
            and digest(text)==base["text_sha"]==base["text_sha256"]=="658e1eb0243c21797ec248613be12fcd707c592238ad6bc4efac7e8e3e3c8be8"
            and digest(wav)==base["reference"]["sha256"]==base["wav_sha"]=="afd31de5c9cde95a6bc9491059deeed45812988fecbc1c24cc97d01a97309dee"
            and base["custody"]==dict(file="C001.ref.txt",sha256=base["text_sha"])
            and base["rate"]==24000 and base["frames"]==266880, "unapproved custody extract")
    return text.decode("utf-8")


def compile_base(contract, folder, approval, reference, turns, custody=None):
    """Match the submitted recipe to a separately pinned episode approval snapshot."""
    from managed_voice import BASE_ID, BASE_REVISION, MANIFEST_SHA
    snapshot = load(asset(folder, approval))
    gen = contract["generation"]
    check_base_generation(gen)
    require(contract["model"] == BASE_ID and contract["model_revision"] == BASE_REVISION
            and contract["model_manifest_sha256"] == MANIFEST_SHA
            and contract["preset"] == "base_fixed_reference" and contract["preset_voice_dialect"] == ""
            and contract["instruct"] == "" and isinstance(contract["model_path"], str)
            and contract["model_path"].strip(),
            "unsupported Base recipe")
    original = asset(folder, contract["original"] if custody is None else custody)
    role = contract["character_id"]
    sampling = {key: gen[key] for key in SAMPLE_KEYS}
    expected = dict(schema="fanren.base-approval/v1", episode_scope=contract["episode_scope"],
                    approved=True, purpose="internal_episode", turns=turns, role=role,
                    speaker=contract["speaker"], registry_id=contract["registry_id"],
                    approval_id=contract["approval_id"], revision=contract["revision"],
            contract_sha=contract["original"]["sha256"], model=BASE_ID, model_revision=BASE_REVISION,
                    model_manifest_sha256=MANIFEST_SHA, seed=contract["seed"], sampling=sampling,
                    wav_sha=digest(reference), text_sha=snapshot["text_sha"],
                    frames=snapshot["frames"], rate=24000, generation=gen)
    if "reconstruction" in contract:
        expected.update(schema="fanren.rebuilt-base-approval/v1", reconstruction=contract["reconstruction"])
    require(canonical(snapshot) == canonical(expected), "fixed reference approval")
    base = dict(expected, character_id=role, reference=contract["reference"],
                original=contract["original"], text_sha256=expected["text_sha"])
    if custody is not None:
        require(digest(canonical(snapshot))=="11454139270554a287877cbb442e41c02cdd233887054c032deb438cd26bf87d",
                "different local extract approval")
        base["custody"]=custody
    verify_material(base, original, reference)
    return base


def runtime_input(folder, base):
    """Recheck both files for the selected role. Return the verified bytes in memory only."""
    original = asset(folder, base.get("custody",base["original"]))
    wav = asset(folder, base["reference"])
    return dict(base, reference_bytes=wav, reference_text=verify_material(base, original, wav))
