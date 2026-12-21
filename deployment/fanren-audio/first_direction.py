"""One planner for reviewed built-in voices, offline inspection and native first takes."""
import math
import re
from pathlib import Path

from first_episode import BUILTINS, canonical, digest, load, require
import managed_voice as mv
import role_cast

SCHEMA = "fanren.builtin-direction/v1"
# Metadata of the pinned CustomVoice config. The generator accepts language and speaker.
DIALECT = {"dylan":"beijing_dialect", "eric":"sichuan_dialect"}
POLICY_PIN = "46084c62a2dc3446a59ffdad695e700645de97541c0bc9133c77f36c93515a8c"
CONTRACT_PINS = {
    "01a29102-9ef6-7976-830f-79c2f0d475af":"c3430ba98de557cb343b7a5ab7585e9fa6bedd195478e542834900f5f8b4f141",
}


def parameters(seed, generation):
    require(type(seed) is int and 0 <= seed < 2**32, "expected uint32 seed")
    mv.check_base_generation(generation)
    for key in mv.SAMPLE_KEYS:
        value = generation[key]
        if key.endswith("top_k"):
            require(type(value) is int and value > 0, "invalid top_k")
        else:
            require(type(value) in (int,float) and math.isfinite(value) and value > 0
                    and (not key.endswith("top_p") or value <= 1), "invalid sampling setting")


def validate(contract):
    parameters(contract["seed"],contract["generation"])
    require(contract["direction_schema"] == SCHEMA and contract["preset"] in BUILTINS
            and contract["preset_voice_dialect"] == DIALECT.get(contract["preset"], "")
            and contract["language"] == "Chinese" and contract["model"] == mv.MODEL_ID
            and contract["model_revision"] == mv.MODEL_REVISION
            and contract["model_manifest_sha256"] == mv.MANIFEST_SHA
            and set(contract["role_style"]) == {"tone","cadence"}
            and "generation_plan" not in contract and contract["instruct"].strip(),
            "wrong built-in direction contract")


def project(contract, text, intent, units, context):
    """Never inherit a different episode's hard-coded style or silently drop a direction."""
    import audio_pace_policy as pace
    validate(contract)
    standard, policy, policy_pin = context
    profile = {k:contract[k] for k in role_cast.VOICE_FIELDS}
    profile.update(tokens_per_second="12.5",max_new_tokens=contract["generation"]["max_new_tokens"])
    combined = contract["instruct"].strip().rstrip("。")+"。"+intent
    plan = pace.plan_generation(standard,policy,units,text=text,intent=combined,reference=contract,
                                profile=profile,role_style=contract["role_style"])
    fixed = "，".join(part.strip() for part in re.split(r"[。；;，,！？!?\n]+",combined) if part.strip())
    require(fixed and fixed in plan["draft_instruction"] and plan["role_style"] == contract["role_style"]
            and plan["text_sha256"] == digest(text.encode()) and plan["maximum_generation_calls"] == 1,
            "filtered or changed voice direction")
    return dict(plan,policy_file_sha256=policy_pin)


def match(plans,slot,plan):
    require(plan["status"]=="ready" and digest(canonical(plan))==plans[slot],
            "unreviewed or over-budget generation plan")


def context(policy_bytes):
    require(digest(policy_bytes)==POLICY_PIN,"wrong project pace policy")
    policy=load(policy_bytes)
    standard=dict(unit="han_character",reference_id="C001 Hanli contract v2",reference_units=47,
                  reference_effective_frames=262800,reference_sample_rate_hz=24000,
                  minimum_ratio_bps=policy["minimum_ratio_bps"],
                  detector=dict(kind="sample_peak",threshold_pcm16="327.68"))
    return standard,policy,POLICY_PIN


def budget(contract, row, units, ctx):
    # Base transmits no instruction. Only evaluate token arithmetic here, never a prompt.
    from audio_pace_policy import plan_generation
    standard,policy,_=ctx
    profile={k:contract[k] for k in role_cast.VOICE_FIELDS}
    profile.update(tokens_per_second="12.5",max_new_tokens=contract["generation"]["max_new_tokens"])
    text=row["spoken_text"]
    return plan_generation(standard,policy,units,text=text,intent=row["performance"],
                           reference=dict(contract,spoken_text=text),profile=profile)


def check_cast(spec, speakers):
    """An enrolled built-in cannot opt out by silently becoming a legacy reference."""
    if spec["issue_id"] in CONTRACT_PINS:
        require(spec["builtin_presets"].keys()==speakers.keys()-set(spec["required_base"])
                and spec.get("voice_register") and spec["detector"]=="sample_peak",
                "wrong built-in roster or detector")


def check_contracts(spec, folder, rows, speakers):
    """Reproduce the disabled projection; real Base approvals are checked separately."""
    from first_episode import asset, load
    pin=CONTRACT_PINS.get(spec["issue_id"])
    if pin is None:
        return
    policy=asset(Path(__file__).resolve().parent,dict(file="project-policy.json",sha256=POLICY_PIN))
    standard,settings,sha=context(policy)
    projection={}
    division=None
    import first_division
    for name,turns in speakers.items():
        ref=spec["contracts"][name]
        c=load(asset(folder,ref))
        proof=None
        if name in spec["required_base"]:
            proof=load(asset(folder,spec["base_approvals"][c["character_id"]]))
            require(proof["approved"] is True,"unapproved fixed voice")
            proof=dict(proof,approved=False)
        key=digest(canonical([name,c["registry_id"],c["approval_id"]]))
        projection[key]=digest(canonical(dict(contract=c,first=ref["first"],representative=ref["representative"],
                                               execution_permitted=False,approval_snapshot=proof)))
        for piece,_ in turns:
            row=rows[piece["turn"]]
            text=row["spoken_text"]
            units=sum("\u4e00"<=ch<="\u9fff" for ch in text)
            if proof is None:
                match(c["turn_plans"],piece["id"],project(c,text,row["performance"],units,(standard,settings,sha)))
            elif spec["issue_id"]==first_division.ISSUE and piece["turn"]==first_division.RULE["turn"]:
                division=first_division.build(first_division.RULE,row,c,(standard,settings,sha),piece,
                                              spec["tsv"]["sha256"],spec["freeze"]["sha256"])
            else:
                require(budget(c,row,units,(standard,settings,sha))["status"]=="ready",
                        "whole Base turn exceeds approved cap: "+piece["turn"])
    require(digest(canonical(projection))==pin,"different contract set or reviewed slots")
    return division
