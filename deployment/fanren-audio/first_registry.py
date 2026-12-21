"""Bind an approved, scoped Library readback to a first-take input index.

Native releases compare the original register to the reviewed input snapshots.
Earlier releases still require an authorized export. Neither path grants execution.
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from first_episode import asset, canonical, digest, load, require, uuid


def native_references(spec, doc, ids):
    """Read registered values and issued IDs independently of any episode input files."""
    import managed_voice
    result = {}
    for name in spec["required_base"]:
        entry = doc["entries"][name]
        material = entry["material"]
        require(set(material)=={"contract_sha","text_sha","wav_sha","model","model_revision"},
                "unexpected reference fields")
        result[name] = dict(material, registry_id=entry["registry_id"], revision=entry["revision"],
                            approval_id=uuid(ids[name]),model_manifest_sha256=managed_voice.MANIFEST_SHA)
    require(result and len({v["registry_id"] for v in result.values()})==len(result),
            "missing or duplicate native references")
    return result


def native_binding(spec,folder):
    """Local half only. verify_review checks these pins against the current native source."""
    require("voice_register" in spec and origin(spec)==spec["library_origin"]
            and spec["library_reader"]==spec["lead"], "wrong native origin")
    refs = {}
    from voice_catalog import scope
    for role,ref in spec["base_approvals"].items():
        snap = load(asset(folder,ref))
        name = snap["speaker"]
        require(name not in refs and snap["role"]==role and snap["approved"] is True
                and snap["purpose"]=="internal_episode" and snap["episode_scope"]==scope(spec),
                "invalid native reference snapshot")
        refs[name] = {k:snap[k] for k in ("registry_id","revision","approval_id","contract_sha",
                                         "text_sha","wav_sha","model","model_revision","model_manifest_sha256")}
    require(refs and refs.keys()==set(spec["required_base"]), "missing native reference")
    pin = digest(canonical(refs))
    require(spec["library"]==dict(provider="voice-register/v1",references_sha256=pin),
            "native input changed")
    return pin


def binding(spec, folder):
    """Check the minimal extract independently of the local per-episode registry."""
    source = spec["library"]
    if "provider" in source:
        return native_binding(spec,folder)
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


PREFIX = "/note\n\nFIRST-LIBRARY/1 "


def origin(spec):
    record = spec["voice_register"]
    return dict(record_id=uuid(record["comment"]), revision="1", sha256=record["sha256"])


def declaration(spec):
    """Prepare the lead's statement only. Never infer selection from registration."""
    from voice_catalog import scope
    require(uuid(spec["lead"]) == uuid(spec["library_reader"]), "not the appointed library reader")
    value = dict(scope=scope(spec), purpose="internal_episode", consumer="managed_first_take",
                 choice="exclusive", origin=origin(spec), reader=spec["lead"],
                 mandate=spec["resource_mandate"], valid_until=spec["valid_until"],
                 execution_permitted=False)
    return PREFIX + canonical(value).decode()


def status(spec, read):
    """Prove one current source designation. Neither an export nor runtime exclusivity."""
    import first_cast
    import voice_inputs
    import voice_sources
    issue = uuid(spec["issue_id"])
    parent = uuid(spec["resource_mandate"]["issue"])
    first_cast.current_project(spec, read)
    doc = voice_inputs.inspect(spec, read, issuing=True)  # source metadata only
    decision, ids = voice_inputs.confirmed(spec, doc, read)
    if "provider" in spec.get("library",{}):
        refs = native_references(spec,doc,ids)
        require(spec["library"]==dict(provider="voice-register/v1",references_sha256=digest(canonical(refs)))
                and spec["input_approval"]==decision, "native source or input decision changed")
    require(datetime.now(timezone.utc) < datetime.fromisoformat(spec["valid_until"]), "expired designation")
    rows = read("issue","comment","list",issue,"--full")
    entries = [r for r in rows if r["content"].startswith(PREFIX.rstrip())]
    require(len(entries)==1, "missing or competing designation")
    row, = entries
    key = uuid(row["id"])
    body = declaration(spec)
    voice_sources.available(row)
    require(row["issue_id"]==issue and row["revision"]==1 and row["content"]==body
            and row["author_type"]=="agent" and row["author_id"]==spec["lead"]
            and row["parent_id"] is None, "invalid designation")
    run, = [r for r in read("issue","runs",issue) if r["id"]==uuid(row["source_task_id"])]
    voice_sources.available(run)
    instant = datetime.fromisoformat
    start, end = instant(run["started_at"]), instant(run["completed_at"])
    require(run["status"]=="completed" and run["issue_id"]==issue and run["agent_id"]==spec["lead"]
            and start <= instant(row["created_at"]) <= end, "designation run not completed")
    targets = {key, spec["voice_register"]["comment"], spec["catalog_mandate"]["comment"],
               spec["resource_mandate"]["comment"], decision["comment"], *ids.values(), *doc["sources"]}
    # These receipts follow designation. A later stop can target them independently.
    receipts = {uuid(value) for kind,value in spec.get("evidence",{}).items()
                if kind in ("reviewer","lead","freeze")}
    for card in (issue,parent):
        items = rows if card==issue else read("issue","comment","list",card,"--full")
        roots = read("issue","comment","list",card,"--roots-only","--summary")
        voice_sources.check_stops(card,items,roots,targets | receipts,preview=False)
        for entry in items:
            if entry["id"] in targets and entry["id"]!=key:
                require(instant(entry["created_at"]) <= start, "designation predates source")
    return dict(status="source_designated", comment=key, sha256=digest(body.encode()),
                completed_at=run["completed_at"], origin=origin(spec), execution_permitted=False)


def verify_review(spec, read, reviewer_row):
    """Caller verifies FIRST-INPUTS and LIBRARY-SOURCE via native_note first."""
    import voice_sources
    proof = status(spec, read)
    require(proof["comment"]==spec["evidence"]["library"] and proof["origin"]==spec["library_origin"]
            and reviewer_row["author_id"]==spec["reviewer"]!=spec["lead"]
            and reviewer_row["id"]==spec["evidence"]["reviewer"], "different reviewed source")
    run, = [r for r in read("issue","runs",spec["issue_id"]) if r["id"]==uuid(reviewer_row["source_task_id"])]
    voice_sources.available(run)
    require(run["status"]=="completed" and run["agent_id"]==spec["reviewer"]
            and run["issue_id"]==spec["issue_id"]
            and datetime.fromisoformat(run["started_at"])>datetime.fromisoformat(proof["completed_at"]),
            "review predates designation")
    return proof


def note(spec):
    if "voice_register" in spec:
        return declaration(spec)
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
    result=dict(library_sha256=binding(spec,args.inputs.absolute()),execution_permitted=False)
    if "voice_register" in spec:
        result["declaration_sha256"]=digest(declaration(spec).encode())
    else:
        result["binding_digest"]=note(spec).split()[-1]
    print(canonical(result).decode())
