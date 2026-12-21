"""Project voice inventory on the original Multica card. Never issues recording rights."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from first_episode import BUILTINS, asset, canonical, digest, load, require, uuid
import managed_voice as voice


PREFIX = "/note\n\nVOICE-REGISTER/1 "
SCOPE = ("workspace_id", "project_id", "issue_id", "episode", "version")


def scope(spec):
    return {k: spec[k] for k in SCOPE}


def identity(spec, speaker, material):
    """Same project, role and purpose share an ID. Only the material identifies a revision."""
    key = [spec["workspace_id"], spec["project_id"], "internal_episode", speaker]
    return digest(canonical(key)), digest(canonical(material))


def validate(spec, record, now):
    require(set(record) == {"scope", "purpose", "lead", "valid_until", "execution_permitted",
                            "sources", "entries", "index_sha256", "pilot_turns"}
            and record["scope"] == scope(spec) and record["purpose"] == "internal_episode"
            and record["execution_permitted"] is False and record["lead"] == uuid(spec["lead"])
            and record["index_sha256"] == spec["reference_index"]["sha256"]
            and record["pilot_turns"] == spec["pilot_turns"]
            and now < datetime.fromisoformat(spec["valid_until"]) <= datetime.fromisoformat(record["valid_until"]),
            "wrong or expired voice register")
    require(isinstance(record["sources"], dict) and record["sources"]
            and all(uuid(k) and re.fullmatch("[a-f0-9]{64}", h) for k,h in record["sources"].items()),
            "missing source pins")
    entries = record["entries"]
    require(len(entries) == spec["roles"] and set(spec["required_base"]) <= entries.keys(),
            "incomplete voice register")
    turns = []
    for name, entry in entries.items():
        require(isinstance(name, str) and name.strip() == name and 0 < len(name) <= 64
                and set(entry) == {"turns", "material", "registry_id", "revision"}
                and isinstance(entry["turns"], list) and entry["turns"], "invalid role")
        turns.extend(entry["turns"])
        material = entry["material"]
        require(identity(spec, name, material) == (entry["registry_id"], entry["revision"]),
                "voice register identity drift")
        if name in spec["required_base"]:
            require(set(material) == {"model", "model_revision", "contract_sha", "wav_sha", "text_sha"}
                    and material["model"] == voice.BASE_ID and material["model_revision"] == voice.BASE_REVISION
                    and all(re.fullmatch("[a-f0-9]{64}", material[k])
                            for k in ("contract_sha", "wav_sha", "text_sha")), "invalid Base material")
        else:
            require(set(material) == {"model", "model_revision", "preset"}
                    and material["model"] == voice.MODEL_ID and material["model_revision"] == voice.MODEL_REVISION
                    and material["preset"] in BUILTINS, "invalid built-in material")
    require(sorted(turns) == [f"P{i:03d}" for i in range(1, spec["count"]+1)]
            and set(spec["pilot_turns"]) <= set(turns), "incomplete or repeated turns")


def build(spec, index, materials, sources):
    """Register independently checked materials. The episode index only supplies turn coverage."""
    require(digest(index) == spec["reference_index"]["sha256"], "wrong project index")
    src = load(index)
    require(src["project_id"] == spec["project_id"] and src["issue_id"] == spec["issue_id"]
            and src["execution_permitted"] is False and set(src["roles"]) == set(materials)
            and src["pilot_turns"] == spec["pilot_turns"], "wrong index scope")
    entries = {}
    for name, material in materials.items():
        key, version = identity(spec, name, material)
        turns = [t["id"] for t in src["turns"] if t["role"] == name]
        require(src["roles"][name]["turns"] == turns, "wrong speaker map")
        entries[name] = dict(turns=turns, material=material, registry_id=key, revision=version)
    return dict(scope=scope(spec), purpose="internal_episode", lead=spec["lead"],
                valid_until=spec["valid_until"], execution_permitted=False, entries=entries,
                sources=sources, index_sha256=digest(index), pilot_turns=spec["pilot_turns"])


def current(spec, read):
    issue = uuid(spec["issue_id"])
    card = read("issue", "get", issue)
    project = read("project", "get", uuid(spec["project_id"]))
    require(card["id"] == issue and card["workspace_id"] == project["workspace_id"] == uuid(spec["workspace_id"])
            and card["project_id"] == project["id"] == spec["project_id"]
            and not card.get("archived_at") and not project.get("archived_at")
            and project["lead_type"] == "agent" and project["lead_id"] == uuid(spec["lead"]),
            "wrong project or lead")
    return card


def records(spec, read):
    issue = spec["issue_id"]
    rows = read("issue", "comment", "list", issue, "--full")
    require(isinstance(rows, list) and all(r["issue_id"] == issue and not any(r.get(k) for k in
            ("restricted", "content_truncated", "thread_folded", "folded_count")) for r in rows),
            "incomplete register history")
    # An edited original (even if the original bytes are restored) is not reusable.
    return [r for r in rows if r.get("content", "").startswith(PREFIX)]


def resolve(spec, rows, now):
    pin = spec["voice_register"]
    require(len(rows) == 1, "missing or conflicting voice register")
    row = rows[0]
    require(row["id"] == uuid(pin["comment"]) and row["issue_id"] == spec["issue_id"]
            and not row.get("restricted") and not row.get("content_truncated")
            and row["author_type"] == "member" and row["author_id"] == uuid(spec["catalog_writer"])
            and not row.get("parent_id") and not row.get("deleted_at") and row["revision"] == 1
            and row["content"].startswith(PREFIX), "incorrect or withdrawn registration")
    raw = row["content"][len(PREFIX):].encode()
    require(digest(raw) == pin["sha256"], "register digest changed")
    doc = load(raw)
    require(canonical(doc) == raw, "noncanonical registration")
    validate(spec, doc, now)
    return doc


def readback(spec, read, now=None):
    current(spec, read)
    return resolve(spec, records(spec, read), now or datetime.now(timezone.utc))


def mandate(spec, read):
    """Pin the actual lead's completed delegation, not a role name or a supplied approval ID."""
    pin = spec["catalog_mandate"]
    parent = uuid(pin["issue"])
    card = read("issue", "get", parent)
    require(card["workspace_id"] == spec["workspace_id"] and card["project_id"] == spec["project_id"]
            and card["id"] == parent and not card.get("archived_at"), "foreign delegation")
    rows = read("issue", "comment", "list", parent, "--thread", uuid(pin["comment"]), "--full")
    row, = [r for r in rows if r["id"] == pin["comment"]]
    require(row["issue_id"] == parent and row["author_type"] == "agent" and row["author_id"] == spec["lead"]
            and row["revision"] == 1 and not row.get("deleted_at") and not row.get("content_truncated")
            and digest(row["content"].encode()) == pin["sha256"]
            and uuid(spec["catalog_writer"]) in row["content"] and spec["issue_id"] in row["content"],
            "unverified delegation")
    run, = [r for r in read("issue", "runs", parent) if r["id"] == uuid(row["source_task_id"])]
    require(run["issue_id"] == parent and run["agent_id"] == spec["lead"] and run["status"] == "completed"
            and datetime.fromisoformat(run["started_at"]) <= datetime.fromisoformat(row["created_at"])
            <= datetime.fromisoformat(run["completed_at"]), "unconfirmed delegation")


def publish(spec, record, read, post):
    """One immutable batch per audio leaf, including retries after a lost reply."""
    require(read("user", "profile", "get")["id"] == uuid(spec["catalog_writer"]),
            "wrong registry writer")
    card = current(spec, read)
    mandate(spec, read)
    validate(spec, record, datetime.now(timezone.utc))
    require(spec["catalog_mandate"]["sha256"] == record["sources"][spec["catalog_mandate"]["comment"]]
            and digest(canonical(record)) == spec["catalog_digest"], "unreviewed registration")
    raw = canonical(record)
    body = PREFIX + raw.decode()
    require(len(body) <= 65536, "voice register too large")
    rows = records(spec, read)
    if not rows:
        require(card["assignee_id"] == spec["lead"] and card["status"] == "backlog"
                and not read("issue", "runs", spec["issue_id"], "--active"), "registration busy")
        key = "voice-register-v1-" + digest(canonical([spec["workspace_id"], spec["project_id"], spec["issue_id"]]))
        result = post("issue", "comment", "add", spec["issue_id"], "--content", body, "--idempotency-key", key)
        comment = result["id"]
    else:
        comment = rows[0]["id"]
    pin = dict(comment=uuid(comment), sha256=digest(raw))
    require(readback(dict(spec, voice_register=pin), read) == record, "unexpected register receipt")
    return pin


def check_release(spec, folder, read):
    import voice_sources
    rule = voice_sources.policy(spec, spec["issue_id"])
    if rule is None and "voice_register" not in spec:
        return  # Older release profiles without a designated native registry.
    mandate(spec, read)
    doc = resolve(spec, records(spec, read), datetime.now(timezone.utc))
    check_inputs(spec, folder, doc)
    if rule:
        import first_division
        first_division.authorized(spec, read)
        voice_sources.audit(spec, rule, doc, read)
        import voice_inputs
        voice_inputs.check_release(spec,folder,doc,read)


def check_inputs(spec, folder, doc):
    """Validate the independent registry, episode contracts and actual recording inputs together."""
    pin = spec["voice_register"]
    require(spec["library_origin"] == dict(record_id=pin["comment"], sha256=pin["sha256"], revision="1")
            and digest(canonical(doc)) == pin["sha256"], "unrelated Library source")
    require(spec["contracts"].keys() == doc["entries"].keys(), "wrong catalog cast")
    if "reference_index" in spec and "tsv" in spec:
        from first_episode import compile_turns
        asset(folder, spec["reference_index"])
        _, speakers = compile_turns(spec,folder)
        check_turns(doc,speakers)
    for name, entry in doc["entries"].items():
        contract = load(asset(folder, spec["contracts"][name]))
        require(contract["speaker"] == name and contract["registry_id"] == entry["registry_id"]
                and contract["revision"] == entry["revision"], "wrong role or registered revision")
        material = entry["material"]
        if name in spec["required_base"]:
            proof = load(asset(folder, spec["base_approvals"][contract["character_id"]]))
            require(proof["turns"] == entry["turns"], "Base turns changed")
        else:
            proof = contract
        require(all(proof[k] == v for k,v in material.items()), "registered voice changed")


def check_turns(doc, speakers):
    require(speakers.keys() == doc["entries"].keys(), "different recording cast")
    for name, turns in speakers.items():
        require(["P"+p["turn"] for p,_ in turns] == doc["entries"][name]["turns"],
                "speaker turn order or membership differs")


def inspect_register(*, audit=False):
    """Read the deployed baseline with the caller's CLI identity. Never export private inputs."""
    from first_release import baseline
    spec = baseline()
    spec.update(spec["roles_binding"])
    def read(*args):
        exe = os.environ["MULTICA_CLI_PATH"] if os.environ.get("MULTICA_TASK_ID") else "multica"
        return load(subprocess.check_output([exe, "--workspace-id", spec["workspace_id"],
                                            *args, "--output", "json"], timeout=25))
    mandate(spec, read)
    doc = readback(spec, read)
    if audit:
        import voice_sources
        count = voice_sources.audit(spec, voice_sources.policy(spec, spec["issue_id"]), doc, read)
        return dict(register=spec["voice_register"], verified_sources=count, execution_permitted=False)
    return dict(register=spec["voice_register"], scope=scope(spec), entries=doc["entries"],
                sources=doc["sources"], execution_permitted=False)


if __name__ == "__main__":
    require(sys.argv[1:] in (["inspect"], ["audit"]), "expected inspect or audit")
    print(canonical(inspect_register(audit=sys.argv[1]=="audit")).decode())
