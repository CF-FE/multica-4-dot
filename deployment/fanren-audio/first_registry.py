"""Bind an approved, scoped Library readback to a first-take input index.

Does not open a global registry, issue approvals, write a model or resolve
paths contained in the source. An authorized reader supplies the export.
"""
import argparse
from datetime import datetime
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from first_episode import asset, canonical, digest, load, require, uuid


def binding(spec, folder):
    """Check the minimal extract independently of the local per-episode registry."""
    source = spec["library"]
    raw = asset(folder, source)
    doc = load(raw)
    ids = ("workspace_id","project_id","issue_id","episode","version")
    require(doc["schema"] == "fanren.library-readback/v1"
            and doc["scope"] == {k:spec[k] for k in ids}
            and doc["purpose"] == "internal_episode" and doc["active"] is True
            and doc["reader"] == uuid(spec["library_reader"])
            and isinstance(doc["revision"],str) and doc["revision"].strip()
            and re.fullmatch("[0-9a-f]{64}",doc["source_sha256"])
            and datetime.fromisoformat(doc["valid_until"]) >= datetime.fromisoformat(spec["valid_until"]),
            "unverified Library origin or validity")
    if spec["library_reader"] == spec["lead"]:
        # The reviewer supplies this pin from the source, independently of the
        # episode table. Equality alone does not authenticate the external store.
        origin = spec.get("library_origin")
        require(isinstance(origin, dict) and isinstance(origin.get("record_id"), str)
                and origin["record_id"].strip()
                and origin.get("revision") == doc["revision"]
                and origin.get("sha256") == doc["source_sha256"]
                and origin["sha256"] not in (source["sha256"],spec["registry"]["sha256"]),
                "missing or inconsistent independent Library origin")
    roles = spec["base_approvals"]
    require(roles and set(roles) == set(doc["references"]), "incomplete Library extract")
    seen = set()
    for role, ref in roles.items():
        approved = load(asset(folder, ref))
        code = approved["registry_id"]
        require(isinstance(code,str) and code.strip() and code not in seen
                and approved["role"] == role and approved["approved"] is True
                and approved["episode_scope"] == doc["scope"] and approved["purpose"] == doc["purpose"],
                "foreign or duplicate Library binding")
        seen.add(code)
        expected = {k:approved[k] for k in ("registry_id","revision","approval_id","contract_sha",
                                          "wav_sha","text_sha","model","model_revision","model_manifest_sha256")}
        uuid(expected["approval_id"])
        require(canonical(doc["references"][role]) == canonical(expected), "Library binding mismatch")
    return digest(raw)


def note(spec):
    links = {k:spec[k] for k in ("workspace_id","project_id","issue_id","episode","version",
                                  "library_reader","valid_until","library","base_approvals","registry")}
    if spec["library_reader"] == spec["lead"]:
        links["library_origin"] = spec["library_origin"]
    return "/note\n\nFIRST-LIBRARY/1 " + digest(canonical(links))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec",type=Path)
    parser.add_argument("inputs",type=Path)
    args=parser.parse_args()
    spec=load(args.spec.read_bytes())
    from first_episode import compile_profile
    compile_profile(spec,args.inputs.absolute())
    print(canonical(dict(library_sha256=binding(spec,args.inputs.absolute()),
                         binding_digest=note(spec).split()[-1], execution_permitted=False)).decode())
