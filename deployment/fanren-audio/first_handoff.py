"""Pin the recording mandate and reviewed target before assembling an executable release."""
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import os
import sys

if __name__=="__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from first_episode import canonical, digest, require, uuid
import first_division
import voice_sources

# These pins identify original decisions only. They do not confer any native authority.
DECISIONS = {
    "C": ("01a29188-15fe-724a-8d8d-b6b92e07476f","025c6907232cfaf9447a3d760db214b3bcdeb7ace867af34f09d6cd8ec9dcf2d",
          "01a2918a-9da3-7108-a738-62455f384c02","3b0cf6c772f30f8530397a0da4685505921765fada30bb47a9ee422478affc0a"),
    "C1": ("01a2919a-f7ad-702e-a641-fbd95ba5ee61","8402a1de527ce5ee4f6898600ee9b1047ef25f3bee0edbd832ac0e9b0ea0452a",
           "01a291d7-3539-7b63-8cb3-e99bdc52a08a","6d904ece227b1b96f3403813781b9eab99f19c3e52cf0dc981af396703662d19"),
    "C2": ("01a2922d-a81e-7b80-b15f-bef6fd1db40d","9368b0a33e04bee55034376a0016ac17c360ef94b11b8e43b810ecf65c8a2bd4",
           "01a2923a-01b1-7c33-9c20-7a56ec7bd792","9888c7a85a78b9927dd8945d226f45bc8c7e86341a5546937df639c80649186e"),
}


def decision(spec, read, refs):
    issue = spec["freeze_issue"]
    question, qsha, answer, asha = refs
    rows = read("issue","comment","list",issue,"--full")
    roots = read("issue","comment","list",issue,"--roots-only","--summary")
    voice_sources.check_stops(issue, rows, roots, {question,answer}, preview=False)
    for key, sha, kind, author in ((question,qsha,"agent",spec["lead"]),
                                   (answer,asha,"member",spec["catalog_writer"])):
        row, = [r for r in rows if r["id"] == key]
        voice_sources.available(row)
        require(row["revision"] == 1 and row["author_type"] == kind and row["author_id"] == author
                and digest(row["content"].encode()) == sha, "decision changed")
    require(row["parent_id"] == question,"wrong decision thread")
    return "original_matched"


# Original project decisions. C identifies the business grant, never a Guard ticket.
REVIEWER = "93625c68-ff37-4f69-bc21-5d1c093b9581"
START = "2026-12-21T14:08:08Z"
END = "2027-01-03T03:41:00Z"


def mandate(spec,read):
    require(spec["issue_id"]==first_division.ISSUE and spec["grant_id"]==DECISIONS["C"][2]
            and spec["reviewer"]==REVIEWER and spec["valid_from"]==START
            and spec["valid_until"]==END and spec["supply_receipt"]==first_division.DELIVERY,
            "different recording mandate")
    require(datetime.fromisoformat(START)<=datetime.now(timezone.utc)<datetime.fromisoformat(END),
            "outside approval period")
    for ref in DECISIONS.values():
        decision(spec,read,ref)
    child=spec["issue_id"]
    voice_sources.check_stops(child,read("issue","comment","list",child,"--full"),
                              read("issue","comment","list",child,"--roots-only","--summary"),
                              {r[k] for r in DECISIONS.values() for k in (0,2)},preview=False)
    first_division.authorized(spec,read)


def inputs(spec):
    """Same target pins for both signers, publisher and consumer. No post IDs from the future."""
    return {k:v for k,v in spec.items() if k not in ("evidence","selected","decisions")}


def note(spec,role):
    require(role in ("reviewer","lead"),"unknown signer")
    body="/note\n\nFIRST-INPUTS/1 "+digest(canonical(inputs(spec)))
    if role=="reviewer" and spec.get("base_approvals") and spec["library_reader"]==spec["lead"]:
        body+="\nLIBRARY-SOURCE/1 "+digest(canonical(spec["library_origin"]))
    return body


def prepare(root,reader,*,pilot=False):
    """Mac read-only preparation. Serialize metadata only, never an enrolled spec, media or a ticket."""
    import first_direction,first_intake,first_registry,first_release
    import first_supply,voice_inputs,voice_catalog
    from first_episode import asset,load,compile_turns
    from first_readiness import freeze
    read=lru_cache(None)(reader)
    base=first_release.baseline()
    require(read("user","profile","get")["id"]==base["catalog_writer"],"publisher required")
    folder=root/("first-supply-review-"+first_supply.REVIEW_SHA[:16])
    source=root/("first-inputs-"+base["issue_id"]+"-"+base["version"])
    for path in (folder,source):
        voice_inputs.private(path)
    review=load(asset(folder,dict(file="review.json",sha256=first_supply.REVIEW_SHA)))
    spec=first_supply.input_spec(review)
    require(not spec.pop("execution_permitted") and spec["enabled"] is False,"expected disabled supply")
    spec.update(grant_id=DECISIONS["C"][2],valid_from=START,reviewer=REVIEWER,issue_number=179,
                supply_receipt=first_division.DELIVERY,freeze_attachment=base["text_attachment"],
                freeze_approval="01a298a3-4795-73dd-9455-ea88eabb5c2b",
                freeze_review="01a298b8-9292-75e9-a81f-fa7aa5fa4f69")
    mandate(spec,read)
    require(freeze(spec,read)=="existing_receipt_matched","unverified freeze")
    rows,speakers=compile_turns(spec,source)
    doc=voice_inputs.inspect(spec,read,issuing=True)
    voice_catalog.check_turns(doc,speakers)
    voice_inputs.check_release(spec,folder,doc,read)
    _,ids=voice_inputs.confirmed(spec,doc,read)
    refs=first_registry.native_references(spec,doc,ids)
    spec["library"]=dict(provider="voice-register/v1",references_sha256=digest(canonical(refs)))
    first_registry.native_binding(spec,folder)
    status=first_registry.status(spec,read)
    first_direction.check_cast(spec,speakers)
    projection=first_direction.check_contracts(spec,folder,rows,speakers)
    require(projection["projection"]==first_supply.DIVISION,"different projected segments")
    import first_cast
    slots=first_cast.slot_inputs(spec,first_supply.dispatch_groups(spec,folder,rows,speakers),projection)
    spec["dispatch_pins"]={slot:first_cast.slot_pin(view) for slot,view in slots.items()}
    expected=first_supply.inventory(review)
    require(digest(canonical(expected))==first_supply.INVENTORY_SHA,"different delivery")
    for key,sha in expected.items():
        if key not in ("C001.ref.txt","C001.wav","NARRATOR.json","NARRATOR.wav"):
            asset(folder if (folder/key).exists() else source,dict(file=key,sha256=sha))
    # Compute exactly what the signers would approve, without writing an active file.
    target=dict(spec,enabled=True)
    first_release.check_baseline(target)
    packet=dict(schema="first-input-review/1",execution_permitted=False,
                target_sha256=digest(canonical(inputs(target))), target_enabled=True,
                disabled_inputs=spec, library_comment=status["comment"], freeze=first_intake.FREEZE,
                inventory=first_supply.INVENTORY_SHA)
    if pilot:
        import first_pair
        verified=readback(packet,read)
        first_release.recording_client()
        import guard_writer
        require(Path(guard_writer.__file__).resolve()==Path(__file__).resolve().with_name("guard_writer.py"),
                "unverified packaged Guard client")
        return dict(first_pair.pilot_index(target,slots,guard=guard_writer),target_sha256=verified["target_sha256"])
    return packet


def proposed(packet):
    require(packet["schema"]=="first-input-review/1" and packet["execution_permitted"] is False
            and packet["target_enabled"] is True and packet["disabled_inputs"]["enabled"] is False,
            "wrong input review state")
    target=dict(packet["disabled_inputs"],enabled=True)
    require(inputs(target)==target and digest(canonical(target))==packet["target_sha256"],
            "altered input target")
    return target


def readback(packet,read):
    """Only called on a freshly recomputed packet. Never create signatures or release files."""
    import first_cast,first_guard
    spec=proposed(packet)
    rows=read("issue","comment","list",spec["issue_id"],"--full")
    evidence=dict(freeze=uuid(packet["freeze"]),library=uuid(packet["library_comment"]))
    for role in ("lead","reviewer"):
        refs=[r for r in rows if r["author_id"]==spec[role] and r["content"]==note(spec,role)]
        require(len(refs)==1,"missing or duplicate "+role+" input receipt")
        evidence[role]=uuid(refs[0]["id"])
    spec["evidence"]=evidence
    posted=first_cast.attest(spec,read)
    first_guard.confirm(spec,posted)
    return dict(status="input_receipts_verified",target_sha256=packet["target_sha256"],
                evidence=evidence,execution_permitted=False)


if __name__=="__main__":
    import subprocess
    import first_release
    from first_episode import load
    require(sys.platform=="darwin" and sys.flags.isolated and sys.flags.dont_write_bytecode and
            not any(os.getenv(k) for k in ("MULTICA_TOKEN","MULTICA_TASK_ID","MULTICA_TASK_ENV_FILE",
                                           "MULTICA_AGENT_ID")), "operator only")
    def read(*args):
        return load(subprocess.check_output(["multica","--workspace-id",first_release.baseline()["workspace_id"],
                                            *args,"--output","json"],timeout=25,stderr=subprocess.DEVNULL))
    require(sys.argv[1:] in ([],["readback"],["pilot-index"]),"expected readback or pilot-index")
    root=Path.home()/".multica/integrations"
    if sys.argv[1:]==["pilot-index"]:
        sys.stdout.buffer.write(canonical(prepare(root,read,pilot=True)))
        sys.exit()
    package=prepare(root,read)
    proposed(package)
    sys.stdout.buffer.write(canonical(readback(package,read) if sys.argv[1:] else package))
