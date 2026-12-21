"""Stage a disabled Base candidate from pinned originals or compare a Library export."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from first_episode import asset, canonical, digest, load, require, uuid
from first_reference import verify_material, SAMPLE_KEYS


def compare(folder, request, reviewed_sha256):
    from managed_voice import BASE_ID, BASE_REVISION, MANIFEST_SHA
    data = load(asset(folder, dict(file=request, sha256=reviewed_sha256)))
    scope = data["scope"]
    ids = ("workspace_id", "project_id", "issue_id")
    require(isinstance(scope, dict) and set(scope) == {*ids, "episode", "version"},
            "invalid material scope")
    for field in ids:
        uuid(scope[field])
    role = data["role"]
    require(data["purpose"] == "internal_episode" and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", role)
            and re.fullmatch(r"[0-9]{2}-[0-9]{2}", scope["episode"])
            and re.fullmatch(r"v[1-9][0-9]*", scope["version"])
            and datetime.fromisoformat(data["valid_until"]) > datetime.now(timezone.utc),
            "invalid or expired material scope")
    rebuilt = "reconstruction" in data
    if rebuilt:
        require(set(data) == {"scope", "purpose", "role", "valid_until", "recipe", "reference",
                              "text_sha", "frames", "seed", "generation", "reconstruction"},
                "rebuilt request must be candidate only")
        original = data["recipe"]
        generation = data["generation"]
        sampling = {k: generation[k] for k in SAMPLE_KEYS}
    else:
        require("recipe" not in data, "explicit reconstruction required")
        original, sampling = data["original"], data["sampling"]
    ref = data["reference"]
    fields = dict(model=BASE_ID, model_revision=BASE_REVISION, model_manifest_sha256=MANIFEST_SHA,
                  contract_sha=original["sha256"], wav_sha=ref["sha256"], text_sha=data["text_sha"])
    base = dict(fields, character_id=role, role=role, original=original, reference=ref,
                text_sha256=data["text_sha"], frames=data["frames"],
                seed=data["seed"], sampling=sampling)
    if rebuilt:
        base.update(reconstruction=data["reconstruction"], generation=generation)
    require(type(base["seed"]) is int, "invalid seed")
    verify_material(base, asset(folder, original), asset(folder, ref))
    result = dict(reviewed_sha256=reviewed_sha256, role=role, execution_permitted=False,
                  write_permitted=False, **fields)
    if "library" not in data:
        # A content reference, never a registry ID or a substitute for readback.
        material = dict(workspace_id=scope["workspace_id"], project_id=scope["project_id"],
                        role=role, purpose=data["purpose"], **fields)
        if rebuilt:
            result.update(reconstruction=data["reconstruction"], historical_original_verified=False)
        return dict(result, schema="fanren.rebuilt-base-candidate/v1" if rebuilt else "fanren.base-candidate/v1", scope=scope,
                    purpose=data["purpose"], valid_until=data["valid_until"],
                    material_sha256=digest(canonical(material)), active=False,
                    prior_registration="unknown", next_step="independent_source_review")

    doc = load(asset(folder, data["library"]))
    require(doc["schema"] == "fanren.library-readback/v1" and doc["active"] is True
            and doc["scope"] == scope and doc["purpose"] == data["purpose"]
            and doc["reader"] == uuid(data["library_reader"])
            and isinstance(doc["revision"], str) and doc["revision"].strip()
            and re.fullmatch("[0-9a-f]{64}", doc["source_sha256"])
            and datetime.fromisoformat(doc["valid_until"]) >= datetime.fromisoformat(data["valid_until"])
            and role in doc["references"], "unknown or incompatible Library coverage")
    entry = doc["references"][role]
    uuid(entry["approval_id"])
    require(isinstance(entry["registry_id"], str) and entry["registry_id"].strip()
            and entry["revision"] and all(entry[k] == v for k, v in fields.items())
            and sum(r["registry_id"] == entry["registry_id"] for r in doc["references"].values()) == 1,
            "Library conflict")
    return dict(result, next_step="reuse_review")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request", type=Path)
    parser.add_argument("reviewed_sha256")
    args = parser.parse_args()
    try:
        result = compare(args.request.parent.absolute(), args.request.name, args.reviewed_sha256)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, OverflowError, RecursionError):
        sys.exit("STOP: verify request pin, original material and Library coverage privately")
    print(canonical(result).decode())
