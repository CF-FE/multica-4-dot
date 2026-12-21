"""Reviewed sentence projections. The roster and the original script remain immutable."""
from first_episode import canonical, digest, require
from role_source import source_slot
import voice_sources

ISSUE = "01a29102-9ef6-7976-830f-79c2f0d475af"
QUESTION = "01a298ed-1ec4-71e1-8ec9-07d3c55cbf80"
REPLY = "01a298ee-5ef6-78e1-ab04-35f17c7776bb"
ACCEPT = "01a298ef-44f8-7457-ad8c-1b04da1b3282"
DELIVERY = "01a29904-6ddd-7044-a7c0-694257c50805"
ACCEPT_SHA = "72ee503202d362f75d95f46ea37ce682c5d1c8f8d2f0701e59564195efcadaf2"
DELIVERY_SHA = "4b6a80dc2408bfa5caf7441e4677dc8592869ea6a42bd337022f2c1ee494a625"
BASIS = {
    QUESTION: ("agent","lead","47a156ac9122cee1b3f59167e6fe7de6396832512b49859b0ca6d809cbc6eed2"),
    REPLY: ("member","catalog_writer","b72c7ac646216a89c6f04a98956a648cd9d62e8bb7c509404c36ee8c61d32fce"),
}
RULE = dict(turn="019", role="NARRATOR", parent="T019_000_175",
            sha256="76e9425cc4c19c77f99829b0fc5a90d5083486768b602a1b505f411550cc6379",
            cuts=[0,83,175], bytes=[0,249,525], caps=[405,443],
            hashes=["f6b4cbb1b678377993f4578180a8f68af9860adb2e0432df91800a5f30e7e91f",
                    "a4070b5ed2063279ccc88a5ae40e64f49594e3a936cbbd452a23ee6ed790093f"])


def authorized(spec, read):
    if spec["issue_id"] != ISSUE:
        return
    parent = spec["freeze_issue"]
    rows = read("issue","comment","list",parent,"--full")
    roots = read("issue","comment","list",parent,"--roots-only","--summary")
    pins = dict(BASIS)
    parents = {REPLY:QUESTION}
    if "supply_receipt" in spec or spec.get("enabled") is True:
        require(spec.get("supply_receipt")==DELIVERY, "unverified receipt")
        pins[ACCEPT] = ("agent","lead",ACCEPT_SHA)
        pins[DELIVERY] = ("member","catalog_writer",DELIVERY_SHA)
        parents.update({ACCEPT:REPLY,DELIVERY:ACCEPT})
    voice_sources.check_stops(parent, rows, roots, set(pins), preview=False)
    child = spec["issue_id"]
    voice_sources.check_stops(child, read("issue","comment","list",child,"--full"),
                             read("issue","comment","list",child,"--roots-only","--summary"),
                             set(pins), preview=False)
    for key,(kind,field,pin) in pins.items():
        row, = [r for r in rows if r["id"] == key]
        voice_sources.available(row)
        require(row["revision"]==1 and row["author_type"]==kind and row["author_id"]==spec[field]
                and digest(row["content"].encode())==pin
                and (key not in parents or row["parent_id"]==parents[key])
                and (key!=DELIVERY or row.get("source_task_id") is None), "changed split or input mandate")


def build(rule, row, contract, context, parent, source, frozen):
    from first_direction import budget
    text = row["spoken_text"]
    turn = rule["turn"]
    require(contract["character_id"]==rule["role"] and row["speaker"]==contract["speaker"]
            and parent==source_slot(turn,row,0,len(text)) and parent["id"]==rule["parent"]
            and parent["sha256"]==rule["sha256"] and rule["cuts"][0]==0
            and rule["cuts"][-1]==len(text) and len(rule["cuts"])==3, "wrong split parent")
    parts = {}
    for i in range(2):
        a,b = rule["cuts"][i:i+2]
        chunk = text[a:b]
        piece = source_slot(turn,row,a,b)
        byte_range = [len(text[:a].encode()),len(text[:b].encode())]
        require(0<=a<b<=len(text) and chunk.endswith("。") and byte_range==rule["bytes"][i:i+2]
                and piece["sha256"]==rule["hashes"][i], "unapproved boundary or phrase")
        units = sum("\u4e00"<=ch<="\u9fff" for ch in chunk)
        plan = budget(contract,dict(row,spoken_text=chunk),units,context)
        require(plan["text_sha256"]==piece["sha256"] and plan["status"]=="ready"
                and plan["maximum_generation_calls"]==1 and plan["generation"]["max_new_tokens"]==rule["caps"][i],
                "wrong segment budget")
        plan["policy_file_sha256"]=context[2]
        parts[piece["id"]]=dict(parent=parent,slot=piece,units=units,byte_range=byte_range,
                                plan_sha256=digest(canonical(plan)))
    projection = digest(canonical([source,frozen,contract,rule,parts,REPLY]))
    left,right = parts.values()
    left.update(projection=projection,sibling=right["slot"])
    right.update(projection=projection,sibling=left["slot"])
    return dict(parts=parts,projection=projection)


def check(spec, division, pilots, groups):
    if not division:
        require("segments" not in spec and spec["issue_id"]!=ISSUE, "missing or foreign split")
        return
    require(spec["issue_id"]==ISSUE and spec.get("segments")==dict(projection=division["projection"],approval=REPLY),
            "unaudited split projection")
    parent = next(iter(division["parts"].values()))["parent"]["id"]
    group, = [g for g in groups.values() if parent in g["targets"]]
    require(parent not in (*pilots,group["first"],group["representative"]), "split would change pilot dependencies")
    takes = spec["count"]+1
    limits = spec["limits"]
    from managed_voice import WALL_SECONDS
    require(takes<=min(limits[k] for k in ("first","calls","claims")) and
            takes*WALL_SECONDS<=limits["gpu_seconds"], "insufficient first-take allowance")
