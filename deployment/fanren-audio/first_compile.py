"""Compile immutable, disabled contract candidates. Never load a model or issue approval."""
import argparse
import os
from pathlib import Path, PureWindowsPath
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))

import first_cast
import first_direction as direction
import first_guard
import first_intake as intake
import first_release
import managed_voice as voice
import role_cast
import voice_catalog
import voice_inputs
import voice_sources
from first_episode import asset, canonical, compile_turns, digest, load, require


HERE=Path(__file__).resolve().parent
MODEL_ROOT=PureWindowsPath("D:/fanren-work/_preparation/model-readiness-20261026/downloads")
PACE=direction.POLICY_PIN
context=direction.context
budget=direction.budget
SNAPSHOT=("01a298bc-8c97-7a02-ad4d-ff189b5b2170","01a298bc-8c37-7917-9c66-23893df640bb",
          "2c17c5596ca65ac5f4d22832f8b48d2119804b584c945357167fa13ce94aa706")
PROPOSAL=("01a298c0-0fa1-7248-8969-63647e588340","01a298c0-0f69-77db-b55a-88fdfb075a29",
          "a41f90ce6c586424d904cddaed7a2fd837dfcdf16284ab332611edc87f4c2c15")
REVIEW=("01a298c1-45dd-7d3f-a555-0914aacb4bee","842de88e87c687e0dd78e989cb1e91c8c28cc18ae8ecc79a43b6d7272295e78d")
REVIEWER="93625c68-ff37-4f69-bc21-5d1c093b9581"
BASE_ROLES={"旁白":"NARRATOR","韩立":"C001"}
REBUILT=dict(revision="base-b-rebuilt-r1",basis_sha256="3fbb9de765b2533c8cdff35a1aa2fa063799eb220debb46a41ae0d615b3c9041")


def base_draft(name, item, scope):
    """An unresolved binding must never pass compile_base as an approved snapshot."""
    material=item["material"]
    gen=item["generation"]
    direction.parameters(item["seed"],gen)
    require(material["model"]==voice.BASE_ID and material["model_revision"]==voice.BASE_REVISION
            and item["model_manifest_sha256"]==voice.MANIFEST_SHA and item["rate"]==24000
            and type(item["frames"]) is int and item["frames"]>0 and item["instruct"]==""
            and canonical(item["sampling"])==canonical({k:gen[k] for k in voice.SAMPLE_KEYS}),
            "fixed voice profile drift")
    draft=dict(schema="fanren.base-approval/v1",approved=False,purpose="internal_episode",
               episode_scope=scope,speaker=name,role=BASE_ROLES[name],**material,
               **{k:item[k] for k in ("turns","registry_id","approval_id","revision","model_manifest_sha256",
                                      "seed","sampling","frames","rate","generation")})
    if draft["role"]=="NARRATOR":
        require(material["contract_sha"]!=item["historical_contract_sha"],"historical recipe substitution")
        draft.update(schema="fanren.rebuilt-base-approval/v1",reconstruction=REBUILT)
    else:
        require(material["contract_sha"]==item["historical_contract_sha"],"original contract changed")
    return draft


def split_option(contract,row,ctx):
    """Proposal only. Do not assign new slots, claims or execution IDs."""
    text=row["spoken_text"]
    candidates=[]
    for pos in range(1,len(text)):
        if text[pos-1]!="。" or not text.endswith("。"):
            continue
        parts=[]
        for start,end in ((0,pos),(pos,len(text))):
            fragment=text[start:end]
            units=sum("\u4e00"<=c<="\u9fff" for c in fragment)
            if not units:
                break
            plan=budget(contract,dict(row,spoken_text=fragment),units,ctx)
            if plan["status"]!="ready":
                break
            parts.append(dict(start=start,end=end,units=units,required=plan["token_budget"]["required_tokens"],
                              applied=plan["generation"]["max_new_tokens"],sha256=digest(fragment.encode())))
        if len(parts)==2:
            candidates.append(parts)
    return min(candidates,key=lambda pair:max(p["required"] for p in pair),default=None)


def compile_one(name, item, rows, pieces, scope, freeze, ctx):
    fixed=name in BASE_ROLES
    # Registration-scoped technical alias for a candidate, never a historical casting claim.
    role=BASE_ROLES[name] if fixed else "REG_"+item["registry_id"][:24]
    require(item["language"]=="Chinese" and item["episode_contract_sha256"] is None,
            "unexpected draft")
    by_id={p["id"]:p for p,_ in pieces}
    first=by_id[item["proposed_first"]]
    rep=by_id[item["proposed_representative"]]
    require(first["sha256"]==item["first_text_sha256"] and (first==rep)==(len(pieces)==1)
            and item["turns"]==["P"+p["turn"] for p,_ in pieces],"invalid role slots")
    contract=dict(character_id=role,identity_note=role,episode_scope=scope,issue_id=scope["issue_id"],
                  speaker=name,episode=scope["episode"],text_version=scope["version"],
                  source_sha256=freeze["source_sha256"],freeze_sha256=digest(canonical(freeze)),
                  model_manifest_sha256=voice.MANIFEST_SHA,model_path=str(MODEL_ROOT/("base" if fixed else "custom_voice")),
                  **{k:item[k] for k in ("seed","generation","instruct","approval_id","language","registry_id","revision")},
                  **{k:item["material"][k] for k in ("model","model_revision")})
    if fixed:
        snapshot=base_draft(name,item,scope)
        contract.update(preset="base_fixed_reference",preset_voice_dialect="",
                        original=dict(file=role+".json",sha256=snapshot["contract_sha"]),
                        reference=dict(file=role+".wav",sha256=snapshot["wav_sha"]))
        if "reconstruction" in snapshot:
            contract["reconstruction"]=snapshot["reconstruction"]
    else:
        preset=item["material"]["preset"]
        seed_key=scope["episode"]+"/"+scope["version"]+"/builtin-r1/"+item["registry_id"]
        require(item["seed"]==int(digest(seed_key.encode())[:8],16) and item["preset_voice_dialect"]=="Chinese"
                and item["generation"]["max_new_tokens"]==1024 and set(item["directions"])==set(item["turns"]),
                "wrong builtin seed, language or cap")
        contract.update(preset=preset,preset_voice_dialect=direction.DIALECT.get(preset,""),
                        spoken_text=rows[first["turn"]]["spoken_text"],direction_schema=direction.SCHEMA,
                        role_style=item["proposed_style"],turn_plans={})
    details=[]
    for piece,_ in pieces:
        row=rows[piece["turn"]]
        text=row["spoken_text"]
        units=sum("\u4e00"<=c<="\u9fff" for c in text)
        require(row["speaker"]==name and digest(text.encode())==piece["sha256"],"foreign line")
        if fixed:
            plan=budget(contract,row,units,ctx)
        else:
            require(item["directions"]["P"+piece["turn"]]==row["performance"], "different scene intent")
            plan=direction.project(contract,text,row["performance"],units,ctx)
            contract["turn_plans"][piece["id"]]=digest(canonical(plan))
            direction.match(contract["turn_plans"],piece["id"],plan)
        b=plan["token_budget"]
        details.append(dict(slot=piece["id"],units=units,text_sha256=piece["sha256"],status=plan["status"],
                            required=b["required_tokens"],applied=plan["generation"]["max_new_tokens"],
                            reserve_limited=b["recovery_reserve_limited"],policy=plan["policy_version"],
                            max_calls=plan["maximum_generation_calls"],instruction="" if fixed else plan["draft_instruction"]))
        if fixed and plan["status"]=="resource_limit":
            details[-1]["split_proposal_only"]=split_option(contract,row,ctx)
    record=dict(contract=contract,first=first["id"],representative=rep["id"],execution_permitted=False,
                approval_snapshot=snapshot if fixed else None)
    return record,details


def compile_all(spec, folder, batch, draft, proposal, policy):
    scope=voice_catalog.scope(spec)
    require(spec["enabled"] is False and batch["execution_permitted"] is draft["execution_permitted"]
            is proposal["execution_permitted"] is False and batch["scope"]==draft["scope"]==proposal["scope"]==scope
            and draft["snapshot_status"]=="draft_only" and draft["freeze_execution"]==spec["freeze_execution"]
            and draft["freeze_comment"]==proposal["freeze"]==intake.FREEZE
            and draft["batch_sha256"]==digest(canonical(batch))==intake.BATCH
            and proposal["source_sha256"]==SNAPSHOT[2], "wrong candidate scope")
    rows,speakers=compile_turns(spec,folder)
    require(batch["entries"].keys()==speakers.keys()==draft["roles"].keys()
            and set(spec["required_base"])==BASE_ROLES.keys()
            and speakers.keys()-BASE_ROLES.keys()==proposal["roles"].keys(), "incomplete cast")
    ctx=context(policy)
    freeze=dict(scope,source_sha256=spec["tsv"]["sha256"],spoken_sha256=spec["spoken"]["sha256"],
                map_sha256=spec["mapping"]["sha256"],execution_id=spec["freeze_execution"])
    catalog,summary={},{}
    for name,entry in batch["entries"].items():
        old=draft["roles"][name]
        item=proposal["roles"].get(name,old)
        require(all(canonical(x[k])==canonical(v) for x in (old,item) for k,v in entry.items()),
                "unregistered input or role swap")
        record,details=compile_one(name,item,rows,speakers[name],scope,freeze,ctx)
        contract=record["contract"]
        catalog[name]=record
        summary[name]=dict(candidate_sha256=digest(canonical(record)),character_id=contract["character_id"],
                          preset=contract["preset"],dialect_metadata=contract["preset_voice_dialect"],
                          role_style=contract.get("role_style"),seed=contract["seed"],turns=details,
                          mode="budget_only" if name in BASE_ROLES else "builtin_plan")
    require(len({r["character_id"] for r in summary.values()})==len(summary)
            and len({summary[n]["seed"] for n in proposal["roles"]})==len(proposal["roles"]),"role or seed collision")
    return dict(scope=scope,freeze=freeze,register=spec["voice_register"],batch_sha256=intake.BATCH,
                input_approval=batch["input_approval"],policy_file_sha256=PACE,proposal=PROPOSAL[2],
                snapshot=SNAPSHOT[2],prior_review=REVIEW[0],execution_permitted=False,roles=summary),catalog


def match_pair(record, original, wav):
    """Compare a real pair to a disabled binding in memory. No activation or copying."""
    from first_reference import verify_material
    c=record["contract"]
    proof=record["approval_snapshot"]
    require(proof["approved"] is False and record["execution_permitted"] is False
            and proof["role"]==c["character_id"] and proof["speaker"]==c["speaker"]
            and all(canonical(proof[k])==canonical(c[k]) for k in
                    ("episode_scope","approval_id","revision","registry_id","seed","generation","model",
                     "model_revision","model_manifest_sha256"))
            and proof.get("reconstruction")==c.get("reconstruction"),"pair binding changed")
    base=dict(proof,character_id=c["character_id"],original=c["original"],reference=c["reference"],
              text_sha256=proof["text_sha"])
    verify_material(base,original,wav)
    return digest(canonical(record))


def issue_files(spec,read):
    parent=spec["freeze_issue"]
    rows=read("issue","comment","list",parent,"--full")
    targets={intake.FREEZE,REVIEW[0],*SNAPSHOT[:2],*PROPOSAL[:2]}
    voice_sources.check_stops(parent,rows,read("issue","comment","list",parent,"--roots-only","--summary"),
                              targets,preview=False)
    def message(key,author):
        row,=[r for r in rows if r["id"]==key]
        voice_sources.available(row)
        return first_cast.native_note(parent,key,author,row["content"],read)
    receipt=message(REVIEW[0],REVIEWER)
    require(digest(receipt["content"].encode())==REVIEW[1] and REVIEWER!=spec["lead"],"review changed")
    for key,attachment,sha in (SNAPSHOT,PROPOSAL):
        original=message(key,spec["lead"])
        item,=[a for a in original["attachments"] if a["id"]==attachment]
        voice_sources.available(item)
        require(item["workspace_id"]==spec["workspace_id"] and item["issue_id"]==parent
                and item["comment_id"]==key and item["uploader_type"]=="agent"
                and item["uploader_id"]==spec["lead"] and 0<item["size_bytes"]<128*1024,
                "unexpected proposal attachment")
        raw=voice_sources.download(spec,attachment,item)
        require(digest(raw)==sha,"proposal changed")
        yield load(raw)


def prepare(spec, folder, read, policy):
    require(spec["enabled"] is False,"disabled only")
    spec=dict(spec,**spec["roles_binding"])
    checked=voice_inputs.stage(spec,folder,read,verify=True)
    require(checked["sha256"]==intake.BATCH and checked["input_approval"]["sha256"]==intake.APPROVAL,
            "input decision changed")
    batch=load(asset(folder,dict(file="input-batch.json",sha256=intake.BATCH)))
    spec.update(freeze_attachment=spec["text_attachment"],evidence=dict(freeze=intake.FREEZE),
                freeze_approval="01a298a3-4795-73dd-9455-ea88eabb5c2b",freeze_review="01a298b8-9292-75e9-a81f-fa7aa5fa4f69")
    posted=first_cast.attest_freeze(spec,read)
    first_guard.confirm(spec,posted)
    draft,proposal=issue_files(spec,read)
    report,catalog=compile_all(spec,folder,batch,draft,proposal,policy)
    receipt=intake.manifest(batch,{name:digest(canonical(record)) for name,record in catalog.items()})
    return report,catalog,receipt


def persist(root,report,catalog,receipt):
    voice_inputs.private(root)
    require(digest(receipt)==intake.RECEIPT_SHA256, "not the reviewed digest batch")
    target=root/intake.REVISION
    files={"summary.json":canonical(report),"manifest.json":receipt,"freeze.json":canonical(report["freeze"])}
    for name,record in catalog.items():
        raw=canonical(record)
        require(digest(raw)==report["roles"][name]["candidate_sha256"],"candidate changed")
        files[record["contract"]["character_id"]+".json"]=raw
    require(len(files)==len(catalog)+3 and all(Path(n).name==n for n in files),"invalid inventory")
    if not target.exists():
        target.mkdir(mode=0o700)
        voice_inputs.private(target)
        for name,raw in files.items():
            with (target/name).open("xb") as stream:
                stream.write(raw)
    voice_inputs.private(target)
    require({f.name for f in target.iterdir()}==files.keys(),"partial candidate")
    for name,raw in files.items():
        asset(target,dict(file=name,sha256=digest(raw)))


if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode",choices=("check","stage"))
    args=ap.parse_args()
    require(sys.platform=="darwin" and sys.flags.isolated and sys.dont_write_bytecode and not any(
        os.getenv(k) for k in ("MULTICA_TOKEN","MULTICA_TASK_ID","MULTICA_TASK_ENV_FILE")), "operator only")
    spec=first_release.baseline()
    root=Path.home()/".multica/integrations"
    def read(*cmd):
        return load(subprocess.check_output(["multica","--workspace-id",spec["workspace_id"],*cmd,
                                             "--output","json"],timeout=35))
    folder=root/("first-inputs-"+spec["issue_id"]+"-"+spec["version"])
    report,catalog,receipt=prepare(spec,folder,read,asset(HERE,dict(file="project-policy.json",sha256=PACE)))
    if args.mode=="stage":
        dst=root/("first-contracts-"+spec["issue_id"])
        dst.mkdir(mode=0o700,exist_ok=True)
        persist(dst,report,catalog,receipt)
    print(canonical(dict(summary=digest(canonical(report)),receipt=digest(receipt),
                         execution_permitted=False)).decode())
