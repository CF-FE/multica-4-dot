"""Load a host-enrolled cast adapter from the protected bridge directory."""
from hashlib import sha256
import json
import re
from types import SimpleNamespace

FIELDS = frozenset(("issue_id", "unit_id", "slot_id", "cast_file", "cast_sha256", "turn", "reference_turn",
                    "character_id", "voice_character_id", "voice", "receipt"))
PARAMETERS = ("preset", "seed", "language", "generation", "preset_voice_dialect", "adopted_voice_evidence")
VOICE_FIELDS = ("preset", "seed", "language", "temperature", "top_p", "preset_voice_dialect")
RECEIPT_FIELDS = ("run_id", "request_sha256", "sha256", "slot_id")


def profile(workspace, enrolled, config, held, pinned, need):
    need(config.resolve(strict=True) == config, "the local protected cast profile path changed")
    content = json.loads(config.read_bytes())
    need(isinstance(content, dict) and set(content) == {"schema", "profiles"} and content["schema"] == 1
         and type(content["schema"]) is int and isinstance(content["profiles"], list), "invalid local cast directory")
    coordinates = ("issue_id", "unit_id", "slot_id")
    matches = [item for item in content["profiles"] if isinstance(item, dict)
               and all(item.get(k) == enrolled[k] for k in coordinates)]
    need(len(matches) == 1 and set(matches[0]) == FIELDS, "missing or ambiguous protected local cast profile")
    bound = matches[0]
    item, digest = bound["cast_file"], bound["cast_sha256"]
    need(isinstance(item, str) and re.fullmatch(r"clou[0-9]+-[0-9]{4}/tools/cast_episode\.py", item)
         and isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest),
         "only an enrolled local cast entry with a verified digest can load")
    need(all(isinstance(bound[k], str) and re.fullmatch(r"[0-9]{3,}", bound[k]) for k in ("turn", "reference_turn"))
         and bound["turn"] != bound["reference_turn"]
         and isinstance(bound["voice"], dict) and set(bound["voice"]) == set(VOICE_FIELDS)
         and isinstance(bound["receipt"], dict) and set(bound["receipt"]) == set(RECEIPT_FIELDS),
         "invalid protected local cast or reference binding")
    path = workspace / item
    need(path.resolve(strict=True) == path, "the pinned local cast module path changed")
    cast = pinned(path, digest)
    ctx = cast.load()
    ctx.rows = cast.core.frozen_rows(ctx.controls)
    turn, reference_turn = bound["turn"], bound["reference_turn"]
    source, voice = (ctx.units[key] for key in (turn, reference_turn))
    observed = cast.slot_record(ctx, reference_turn)
    origin = observed.get("origin", {}) if observed and observed["state"] == "SKIPPED" else {}
    receipt = bound["receipt"]
    need(all(origin.get(k) == receipt[k] for k in RECEIPT_FIELDS if k != "slot_id") and
         origin.get("source_slot", {}).get("id") == receipt["slot_id"], "the original local voice receipt differs")
    need((cast.SCOPE["issue_id"], cast.SCOPE["text_version"], cast.SCOPE["source_sha256"],
          source["source_slot"]["id"], sha256(source["spoken_text"].encode("utf-8")).hexdigest(),
          source["character_id"], voice["character_id"]) ==
         (enrolled["issue_id"], enrolled["transcript_revision"], enrolled["transcript_sha256"], enrolled["slot_id"],
          enrolled["line_sha256"], bound["character_id"], bound["voice_character_id"]),
         "the pinned cast, original role or frozen transcript differs")
    actual = {**voice, **voice["generation"]}
    need(all(type(actual[k]) is type(bound["voice"][k]) and actual[k] == bound["voice"][k] for k in VOICE_FIELDS),
         "the pinned local voice settings differ")
    if held is not None:
        cast.verify_model(ctx, held)
    selection = {**source["owner_selection"], "preset": voice["preset"]}
    ctx.units = {turn: {**source, **{k: voice[k] for k in PARAMETERS},
                       "owner_selection": selection, "identity_note": source["character_id"]}}
    engine = SimpleNamespace(source_slot=cast.base.source_slot, selection=lambda context, key: context.units[key]["owner_selection"])
    episode = SimpleNamespace(SCOPE=cast.SCOPE, EPISODE=cast.EPISODE, FIRST_SHA=cast.base.FIRST_SHA, engine=engine)
    return episode, ctx
