"""Minimal one-episode inputs. Build only from a pinned disabled batch and actual custody receipts."""
from datetime import datetime, timezone
from pathlib import Path

import first_division as division
import first_intake as intake
import first_readiness as readiness
import first_release
import first_reference
import voice_catalog
from first_episode import asset, canonical, digest, load, require, uuid

HAN = "8b83860f535442a9bfbee083df9466230b7e09058e763bbfbe35bf55d8fe4ae0"
ACCEPT = division.ACCEPT
DIVISION = "9308152700b95f66f1c0f5156938337d874c3fae1c53ef93fa18b8d76d21ceaf"


def mandate(read):
    from first_cast import current_project, native_note
    spec=first_release.baseline()
    spec.update(spec["roles_binding"])
    card=current_project(spec,read)
    require(card["assignee_id"]==spec["lead"] and card["assignee_type"]=="agent"
            and card["status"]=="backlog" and not read("issue","runs",spec["issue_id"],"--active")
            and datetime.now(timezone.utc)<datetime.fromisoformat(spec["valid_until"])
            and read("user","profile","get")["id"]==spec["catalog_writer"], "changed custody conditions")
    division.authorized(spec,read)
    row,=[r for r in read("issue","comment","list",spec["freeze_issue"],"--thread",ACCEPT,"--full")
          if r["id"]==ACCEPT]
    require(row["parent_id"]==division.REPLY and digest(row["content"].encode())==
            division.ACCEPT_SHA, "custody acceptance changed")
    native_note(spec["freeze_issue"],ACCEPT,spec["lead"],row["content"],read)
    for pair in readiness.DECISIONS.values():
        readiness.decision(spec,read,pair)
    readiness.source_index(spec,read)
    return spec


def bind_local(record, original, wav):
    """Return only the exact transcript to the local packaging process, never the old contract."""
    from first_compile import match_pair
    require(digest(canonical(record))==HAN, "different C001 application")
    require(match_pair(record,original,wav)==HAN,"wrong local reference")
    return load(original)["selected_voice"]["reference"]["text"].encode()


def snapshots(spec, folder, contracts, read):
    """Construct the exact files proposed for review. No claim, model or release enrollment."""
    import first_direction
    from first_episode import compile_turns
    import role_source
    batch=load(asset(folder,dict(file="input-batch.json",sha256=intake.BATCH)))
    doc=voice_catalog.readback(spec,read)
    rows,speakers=compile_turns(spec,folder)
    voice_catalog.check_turns(doc,speakers)
    report=load(asset(contracts,dict(file="summary.json",sha256=readiness.SUMMARY)))
    freeze=asset(contracts,dict(file="freeze.json",sha256=digest(canonical(report["freeze"]))))
    policy=asset(Path(__file__).resolve().parent,dict(file="project-policy.json",sha256=first_direction.POLICY_PIN))
    ctx=first_direction.context(policy)
    data={"freeze.json":freeze}
    refs,registry,approvals,presets,source={}, {}, {}, {}, {}
    for name,item in report["roles"].items():
        role=item["character_id"]
        obj=load(asset(contracts,dict(file=role+".json",sha256=item["candidate_sha256"])))
        c=obj["contract"]
        require(c["speaker"]==name and c["approval_id"]==batch["entries"][name]["approval_id"]
                and obj["execution_permitted"] is False and c["freeze_sha256"]==digest(freeze)
                and c["registry_id"]==doc["entries"][name]["registry_id"],"changed input approval")
        path=role+".episode.json"
        data[path]=canonical(c)
        refs[name]=dict(file=path,sha256=digest(data[path]),first=obj["first"],representative=obj["representative"])
        entry=dict(approval_id=c["approval_id"],revision=c["revision"],character_id=role,
                   contract_sha256=refs[name]["sha256"])
        if name in spec["required_base"]:
            snap=obj["approval_snapshot"]
            require(snap["approved"] is False and snap["turns"]==doc["entries"][name]["turns"]
                    and all(snap[k]==v for k,v in doc["entries"][name]["material"].items()),"changed Base source")
            # Approved internal use was decided on the parent card. Activation is independently guarded.
            snap=dict(snap,approved=True)
            file=role+".snapshot.json"
            data[file]=canonical(snap)
            approvals[role]=dict(file=file,sha256=digest(data[file]))
            entry.update(base_approval_sha256=approvals[role]["sha256"],reference_sha256=snap["wav_sha"])
            source[role]={k:snap[k] for k in ("registry_id","revision","approval_id","contract_sha",
                       "wav_sha","text_sha","model","model_revision","model_manifest_sha256")}
            if role==division.RULE["role"]:
                row=rows[division.RULE["turn"]]
                parent=role_source.source_slot(division.RULE["turn"],row,0,len(row["spoken_text"]))
                result=division.build(division.RULE,row,c,ctx,parent,spec["tsv"]["sha256"],digest(freeze))
                require(result["projection"]==DIVISION,"different segment projection")
        else:
            entry["builtin_preset"]=presets[name]=c["preset"]
        registry[c["registry_id"]]=entry
    require(set(approvals)=={"C001","NARRATOR"} and len(registry)==len(refs)==spec["roles"],"wrong inventory")
    data["registry.json"]=canonical(dict(references=registry))
    origin=dict(record_id=spec["voice_register"]["comment"],revision="1",sha256=spec["voice_register"]["sha256"])
    # This review inventory deliberately contains no enabled manifest or active Library record.
    review=dict(scope=batch["scope"],valid_until=spec["valid_until"],question=division.QUESTION,
                answer=division.REPLY,acceptance=ACCEPT,input_approval=batch["input_approval"],
                execution_permitted=False,library_origin=origin,references=source,
                builtin_presets=presets,contracts=refs,base_approvals=approvals,
                freeze=dict(file="freeze.json",sha256=digest(freeze)),
                registry=dict(file="registry.json",sha256=digest(data["registry.json"])),
                segments=dict(projection=DIVISION,approval=division.REPLY))
    return data,review


def immutable(target, files):
    require(all(Path(n).name==n and n not in (".","..") for n in files),"invalid bundle")
    target.mkdir(mode=0o700,exist_ok=False)
    for name,content in files.items():
        with (target/name).open("xb") as out:
            out.write(content)
        (target/name).chmod(0o400)
    target.chmod(0o500)
    verify(target,{k:digest(v) for k,v in files.items()})


def verify(target,pins):
    require(target.resolve(strict=True)==target and set(p.name for p in target.iterdir())==pins.keys(),
            "inventory changed")
    for name,pin in pins.items():
        asset(target,dict(file=name,sha256=pin))


REVIEW_SHA = "079e2105ac9b214ebe6b2cfaf6ba1ea282738c08d38a3bcf091c463d6cf1d900"


def input_spec(review):
    require(digest(canonical(review)) == REVIEW_SHA, "not the delegated input revision")
    spec = first_release.baseline()
    spec.update(spec["roles_binding"])
    spec.update({k:review[k] for k in ("contracts","base_approvals","segments","builtin_presets",
                                      "library_origin","input_approval","registry","freeze")})
    spec.update(detector="sample_peak", execution_permitted=False,
                custody={"C001":dict(file="C001.ref.txt",sha256=review["references"]["C001"]["text_sha"])})
    return spec


def inventory(review):
    """Bind the local-only inputs separately from the one-way delivery."""
    spec = input_spec(review)
    refs = [spec[k] for k in ("tsv","spoken","mapping","reference_index","source","registry","freeze")]
    refs += list(spec["contracts"].values()) + list(spec["base_approvals"].values())
    primary = {ref["file"]:ref["sha256"] for ref in refs}
    require(len(primary)==len(refs), "filename collision")
    for key, material in review["references"].items():
        primary[key+".wav"] = material["wav_sha"]
    primary["NARRATOR.json"] = review["references"]["NARRATOR"]["contract_sha"]
    primary["C001.ref.txt"] = review["references"]["C001"]["text_sha"]
    return primary


def shipment(review):
    # The custodian retains the old contract. Both transcripts must resolve on the receiver.
    omit = {"C001.wav","C001.ref.txt","NARRATOR.json"}
    return {k:v for k,v in inventory(review).items() if k not in omit}


def local_record(review, data, role):
    entry = review["contracts"]["韩立" if role=="C001" else "旁白"]
    contract = load(data[entry["file"]])
    snapshot = load(data[review["base_approvals"][role]["file"]])
    return dict(contract=contract, first=entry["first"], representative=entry["representative"],
                execution_permitted=False,approval_snapshot=dict(snapshot,approved=False))


def build_narrator(record,text,wav):
    """The retained prompt never travels with the one-way shipment."""
    from first_compile import match_pair
    c=record["contract"]
    selected=dict(model=c["model"],revision=c["model_revision"],mode="base_fixed_reference",
                  reference=dict(text=text,sha256=digest(wav)),clone_prompt_creation=dict(ref_text=text),
                  generation_call=c["generation"])
    recipe=canonical(dict(schema=first_reference.REBUILT,canonical_id="NARRATOR",selected_voice=selected,
                          reconstruction=c["reconstruction"],seed=c["seed"]))
    require(match_pair(record,recipe,wav)==digest(canonical(record)), "narrator drift")
    return recipe


def check_bytes(files,pins):
    require(files.keys()==pins.keys() and all(digest(files[k])==v for k,v in pins.items()),
            "unapproved, incomplete or changed supply")


def receive(target, review, files, text, open_pair, secure):
    """One receiver attempt. Any interruption leaves the original directory for reconciliation."""
    from first_episode import check_supply
    spec = input_spec(review)
    check_bytes(files, shipment(review))
    narrator = build_narrator(local_record(review,files,"NARRATOR"),text,files["NARRATOR.wav"])
    han = local_record(review,files,"C001")
    require(digest(canonical(han))==HAN, "unconfirmed C001 binding")
    require(target.parent.resolve(strict=True)==target.parent and not target.is_symlink(), "redirected directory")
    target.mkdir(mode=0o700,exist_ok=False)
    secure(target)
    original, wav = open_pair()
    transcript = bind_local(han,original,wav)
    del original
    files=dict(files, **{"C001.ref.txt":transcript,"C001.wav":wav,"NARRATOR.json":narrator})
    pins=inventory(review)
    check_bytes(files,pins)
    for name,raw in files.items():
        with (target/name).open("xb") as stream:
            stream.write(raw)
    verify(target,pins)
    return check_supply(spec,target)


# The delivery receipt attests only this disabled, receiver-compiled input set.
# Never accept a receipt or the verification target from a proposed release.
DELIVERY = division.DELIVERY
INVENTORY_SHA = "dbe777bb881e1bf06f9c17d92a74cebd351e408cdee4fba556874c337f7b10f6"


def compare_release(spec, review):
    expected=input_spec(review)
    for field in ("source","tsv","mapping","reference_index","spoken","segments","registry",
                  "library_origin","contracts","base_approvals","builtin_presets","freeze",
                  "required_base","custody","voice_register","input_approval","pilot_turns","detector"):
        require(canonical(spec[field])==canonical(expected[field]),"different reviewed input: "+field)
    require(digest(canonical(inventory(review)))==INVENTORY_SHA,"different received inventory")


def verify_publisher(spec, folder, read):
    """Validate the producer's portion. The actual worker always runs compile_profile on physical inputs."""
    from first_episode import compile_turns
    import first_direction, first_quota, managed_voice
    require(spec["issue_id"]==division.ISSUE and spec["enabled"] is True
            and spec["supply_receipt"]==DELIVERY and spec["issue_number"]==179
            and spec["directory"]=="clou179-1201", "wrong custody release")
    uuid(spec["grant_id"])
    first_quota.validate_limits(spec["limits"])
    rows, speakers=compile_turns(spec,folder)
    review=load(asset(folder,dict(file="review.json",sha256=REVIEW_SHA)))
    compare_release(spec,review)
    division.authorized(spec,read)
    # Private material is deliberately absent here. No fallback if any other file is missing.
    for name,pin in inventory(review).items():
        if name not in ("C001.ref.txt","C001.wav","NARRATOR.json","NARRATOR.wav"):
            asset(folder,dict(file=name,sha256=pin))
    first_direction.check_cast(spec,speakers)
    projection=first_direction.check_contracts(spec,folder,rows,speakers)
    require(spec.get("dispatch_pins")==dispatch_pins(spec,folder,rows,speakers,projection),
            "unverified dispatch roster")
    require(projection["projection"]==DIVISION and
            spec["count"]+1<=min(spec["limits"][k] for k in ("first","claims","calls"))
            and (spec["count"]+1)*managed_voice.WALL_SECONDS<=spec["limits"]["gpu_seconds"],
            "wrong projected release or insufficient capacity")


def dispatch_groups(spec,folder,rows,speakers):
    from first_episode import role_group
    groups={}
    for name, turns in speakers.items():
        ref=spec["contracts"][name]
        c=load(asset(folder,ref))
        require(c["speaker"]==name and c["character_id"] not in groups, "duplicate or switched role")
        groups[c["character_id"]]=role_group(spec,rows,turns,ref,c,{})
    return groups


def dispatch_pins(spec,folder,rows,speakers,projection):
    from first_cast import roster
    return roster(spec,dispatch_groups(spec,folder,rows,speakers),projection)
