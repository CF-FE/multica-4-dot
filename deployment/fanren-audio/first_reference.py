"""Read-only fixed-reference adapter. No approval issuance or model calls."""
import math
import struct

from first_episode import asset, canonical, digest, load, require

SAMPLE_KEYS = ("temperature", "top_p", "top_k", "subtalker_temperature",
               "subtalker_top_p", "subtalker_top_k")


def verify_material(base, original_bytes, wav_bytes):
    """Read only an explicitly supported source schema, never infer missing values."""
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
    replay = doc["replay_evidence"]
    seed = replay["seed_setting"]["question"]
    require(type(seed) is int and 0 <= seed < 2**32 and seed == base["seed"], "fixed seed")
    call = voice["generation_call"]
    require(type(call) is dict, "missing generation call")
    defaults = replay.get("effective_generation_defaults_merged", {})
    require(type(defaults) is dict, "malformed effective defaults")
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


def compile_base(contract, folder, approval, reference, turns):
    """Match the submitted recipe to a separately pinned episode approval snapshot."""
    from managed_voice import BASE_ID, BASE_REVISION, MANIFEST_SHA
    snapshot = load(asset(folder, approval))
    gen = contract["generation"]
    require(contract["model"] == BASE_ID and contract["model_revision"] == BASE_REVISION
            and contract["model_manifest_sha256"] == MANIFEST_SHA
            and contract["preset"] == "base_fixed_reference" and contract["preset_voice_dialect"] == ""
            and contract["instruct"] == "" and isinstance(contract["model_path"], str)
            and contract["model_path"].strip() and set(gen) == set(SAMPLE_KEYS) | {
                "do_sample", "subtalker_dosample", "max_new_tokens"}
            and gen["do_sample"] is True and gen["subtalker_dosample"] is True
            and type(gen["max_new_tokens"]) is int and 1 <= gen["max_new_tokens"] <= 2048,
            "unsupported Base recipe")
    original = asset(folder, contract["original"])
    role = contract["character_id"]
    sampling = {key: gen[key] for key in SAMPLE_KEYS}
    expected = dict(schema="fanren.base-approval/v1", episode_scope=contract["episode_scope"],
                    approved=True, purpose="internal_episode", turns=turns, role=role,
                    speaker=contract["speaker"], registry_id=contract["registry_id"],
                    approval_id=contract["approval_id"], revision=contract["revision"],
                    contract_sha=digest(original), model=BASE_ID, model_revision=BASE_REVISION,
                    model_manifest_sha256=MANIFEST_SHA, seed=contract["seed"], sampling=sampling,
                    wav_sha=digest(reference), text_sha=snapshot["text_sha"],
                    frames=snapshot["frames"], rate=24000, generation=gen)
    require(canonical(snapshot) == canonical(expected), "fixed reference approval")
    base = dict(expected, character_id=role, reference=contract["reference"],
                original=contract["original"], text_sha256=expected["text_sha"])
    verify_material(base, original, reference)
    return base


def runtime_input(folder, base):
    """Recheck both files for the selected role. Return the verified bytes in memory only."""
    original = asset(folder, base["original"])
    wav = asset(folder, base["reference"])
    return dict(base, reference_bytes=wav, reference_text=verify_material(base, original, wav))
