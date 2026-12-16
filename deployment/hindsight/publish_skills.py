"""Preview or publish one prepared Multica skill. Never remove files or replace mounts."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import UUID
import zipfile


def bundle(source):
    files = {}
    for path in sorted(source.rglob("*")):
        name = path.relative_to(source).as_posix()
        if path.is_symlink() or any(part.startswith(".") or part == "__pycache__"
                                    for part in name.split("/")):
            raise ValueError(f"Use a clean staging directory: {name}")
        if path.is_file():
            files[name] = path.read_bytes().decode("utf-8")
    header = files["SKILL.md"].split("---", 2)
    match = re.search(r"^name: +([a-z0-9-]+) *$", header[1], re.M) if len(header) == 3 else None
    if not match or header[0]:
        raise ValueError("Expected SKILL.md with a simple name in YAML front matter")
    return match[1], files


def contents(skill):
    return {"SKILL.md": skill["content"], **{f["path"]: f["content"] for f in skill["files"]}}


def publish(args, cli):
    name, files = bundle(args.source)
    matches = [s for s in cli("skill", "list") if s["name"] == name]
    if len(matches) > 1:
        raise ValueError("Ambiguous skill name")
    sid = matches[0]["id"] if matches else None
    if args.skill_id and str(args.skill_id) != sid:
        raise ValueError("Skill ID/name mismatch")
    if args.apply and sid and not args.skill_id:
        raise ValueError("Existing skill requires --skill-id on apply")

    def read():
        current = cli("skill", "get", sid, "--with-content")
        if (current["workspace_id"], current["id"], current["name"]) != (str(args.workspace_id), sid, name):
            raise ValueError("Skill identity changed")
        return current

    skill = read() if sid else None
    old = contents(skill) if skill else {}
    changes = [p for p in files if files[p] != old.get(p)]
    mounts = {str(a): cli("agent", "skills", "list", str(a)) for a in args.attach_agent}
    states = {a: {s["id"]: s["enabled"] for s in rows} for a, rows in mounts.items()}
    plan = dict(skill=name, id=sid, revision=skill and skill["revision"], changes=changes,
                retained=sorted(old.keys() - files.keys()),
                mounts={a: rows.get(sid, "add") for a, rows in states.items()})
    print(json.dumps(plan, ensure_ascii=False), flush=True)
    if not args.apply:
        return
    args.backup_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=args.backup_dir, prefix=name+"-",
                                     suffix=".json", delete=False, encoding="utf-8") as out:
        json.dump(dict(workspace_id=str(args.workspace_id), skill=skill, mounts=mounts), out)
        print("Backup", out.name, flush=True)
    if not sid:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / (name + ".zip")
            with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
                for path, body in files.items():
                    z.writestr(path, body)
            result = cli("skill", "import", "--file", str(archive), "--on-conflict", "fail")
        sid = result.get("skill", result)["id"]
        skill = read()
        # v0.16.0 can skip a root LICENSE in ZIP imports. Only fill missing
        # attachments on this exact new ID. Never overwrite a concurrent edit.
        imported = contents(skill)
        if skill["revision"] != 1 or any(files.get(k) != v for k, v in imported.items()):
            raise RuntimeError(f"Unexpected import readback for {sid}; check before continuing")
        changes = sorted(files.keys() - imported.keys())
    expected = contents(skill)
    for path in sorted(changes, key=lambda p: p == "SKILL.md"):
        cmd = (("skill", "update", sid) if path == "SKILL.md" else
               ("skill", "files", "upsert", sid, "--path", path))
        revision = skill["revision"]
        cli(*cmd, "--base-revision", str(revision), "--content-stdin", data=files[path])
        skill = read()
        expected[path] = files[path]
        if skill["revision"] != revision + 1 or contents(skill) != expected:
            raise RuntimeError(f"Unexpected readback after {path}; reconcile before continuing")
    if contents(skill) != {**old, **files}:
        raise RuntimeError("Skill readback mismatch; check the original ID before retrying")
    for agent, before in states.items():
        if sid not in before:
            cli("agent", "skills", "add", agent, "--skill-ids", sid)
        after = {s["id"]: s["enabled"] for s in cli("agent", "skills", "list", agent)}
        if after != {sid: True, **before}:
            raise RuntimeError(f"Agent mount drift: {agent}")
    print(json.dumps(dict(verified=sid, revision=skill["revision"], files=len(files),
                          disabled=[a for a, rows in states.items() if rows.get(sid) is False])))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace-id", required=True, type=UUID)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--skill-id", type=UUID)
    parser.add_argument("--attach-agent", type=UUID, action="append", default=[])
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-dir", type=Path)
    args = parser.parse_args()
    if args.apply and not args.backup_dir:
        parser.error("--apply requires --backup-dir")

    def cli(*parts, data=None):
        cmd = ["multica", "--workspace-id", str(args.workspace_id), *parts, "--output", "json"]
        raw = subprocess.check_output(cmd, input=data.encode() if data is not None else b"", timeout=60)
        return json.loads(raw) if raw.strip() else None

    publish(args, cli)


if __name__ == "__main__":
    main()
