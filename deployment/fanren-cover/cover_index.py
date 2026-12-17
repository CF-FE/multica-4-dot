"""Windows original Run only. Publish a verified cover reference to the assembly input index."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from assets import _native_id, _png_size

ACTION = "cover.adopt"
INDEX = "assembly-input-index.json"


def check(condition):
    if not condition:
        raise PermissionError("unverified cover or changed scope")


def digest(raw):
    return sha256(raw).hexdigest()


def read_file(path):
    check(path.resolve() == path and path.is_file() and path.stat().st_size <= 64_000_000)
    return path.read_bytes()


def native(workspace, *args):
    cli = os.environ["MULTICA_CLI_PATH"]
    check(Path(cli).is_absolute())
    command = [cli, "--workspace-id", workspace, *args]
    if args[:2] != ("attachment", "download"):
        command.extend(["--output", "json"])
    return json.loads(subprocess.check_output(command, timeout=90, stderr=subprocess.DEVNULL))


def attachment(workspace, identifier):
    with tempfile.TemporaryDirectory() as folder:
        result = native(workspace, "attachment", "download", identifier, "-o", folder)
        check(result["id"] == identifier)
        path, = Path(folder).resolve().iterdir()
        return read_file(path)


def original(folder, actor, episode):
    check(folder.resolve(strict=True) == folder)
    path = folder / INDEX
    if not os.path.lexists(path):
        return None
    raw = read_file(path)
    data = json.loads(raw)
    check(set(data) == {"schema", "issue_id", "episode", "cover", "package_args"}
          and data["schema"] == "episode-assembly-inputs/v1"
          and data["issue_id"] == actor["issue"] and data["episode"] == episode)
    item = data["cover"]
    check(re.fullmatch("r[1-9][0-9]*", item["version"])
          and item["path"] == f'inputs/cover-{item["version"]}.png'
          and data["package_args"] == package_args(item)
          and digest(read_file(folder.parent/item["path"])) == item["sha256"])
    return raw


def package_args(item):
    return {"--cover": item["path"], "--cover-sha": item["sha256"],
            "--cover-comment": item["approval_comment_id"]}


def stage(folder, data):
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
        return Path(f.name)


def publish(folder, actor, episode, prior, data, png):
    # Serialize managed writers; never overwrite a previous PNG or historical snapshot.
    path = folder / INDEX
    lock = folder / ".cover-adopt.lock"
    lock.mkdir()
    try:
        check(original(folder, actor, episode) == prior)
        if prior is not None:
            archive = folder / ("assembly-input-index." + digest(prior) + ".json")
            if not os.path.lexists(archive):
                with archive.open("xb") as f:
                    f.write(prior)
            check(read_file(archive) == prior)
        target = folder.parent / data["cover"]["path"]
        if not os.path.lexists(target):
            temp = stage(folder, png)
            try:
                os.link(temp, target)
            finally:
                temp.unlink()
        check(read_file(target) == png)
        temp = stage(folder, json.dumps(data, ensure_ascii=False, indent=2).encode())
        try:
            check(original(folder, actor, episode) == prior)
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
        raw = original(folder, actor, episode)
        check(json.loads(raw) == data)
        return digest(raw)
    finally:
        lock.rmdir()


def run(mode, episode, version, comment, asset, guard):
    check(re.fullmatch(r"[0-9]{2}-[0-9]{2}", episode) and re.fullmatch(r"r[1-9][0-9]*", version))
    _native_id(comment)
    _native_id(asset)
    policy = json.loads(read_file(HERE/"policy.json"))
    context = guard.resolve(ACTION)
    actor, _, rules = context
    ws = actor["workspace"]
    check(ws == policy["workspace"] and actor["project"] == policy["project"])
    issue = native(ws, "issue", "get", actor["issue"])
    project = native(ws, "project", "get", actor["project"])
    check(issue["workspace_id"] == project["workspace_id"] == ws and issue["id"] == actor["issue"]
          and issue["project_id"] == project["id"] == actor["project"]
          and issue["assignee_type"] == "agent" and issue["assignee_id"] == actor["agent"]
          and project["lead_type"] == "agent" and project["lead_id"] == policy["lead"]
          and issue["status"] == "in_progress" and not issue.get("archived_at") and not project.get("archived_at"))
    number = issue["identifier"].lower().replace("clou-", "clou", 1)
    check(re.fullmatch("clou[1-9][0-9]*", number))
    folder = HERE.parent / (number+"-"+episode.replace("-", "")) / "inputs"
    prior = original(folder, actor, episode)
    rows = native(ws, "issue", "comment", "list", actor["issue"], "--thread", comment, "--full")
    row, = [r for r in rows if r["id"] == comment]
    check(row["issue_id"] == actor["issue"] and row["author_type"] == "agent"
          and row["author_id"] == policy["designer"] and row["revision"] == 1 and not row.get("deleted_at"))
    item, = [i for i in row["attachments"] if i["id"] == asset]
    png = attachment(ws, asset)
    width, height = _png_size(png)
    check(item.get("comment_id", comment) == comment and len(png) == item["size_bytes"]
          and width == height == 1254 and digest(png) in row["content"]
          and re.search(r"(?<![a-zA-Z0-9])"+version+r"(?![0-9])", row["content"]))
    cover = dict(version=version, attachment_id=asset, path=f"inputs/cover-{version}.png",
                 sha256=digest(png), bytes=len(png), width=width, height=height,
                 original_attachment_comment_id=comment, scope="episode_cover_only")
    if prior is not None:
        current = json.loads(prior)["cover"]
        if all(current[k] == v for k,v in cover.items()):
            return dict(status="already_indexed", index_sha=digest(prior))
        check(int(version[1:]) > int(current["version"][1:]) and current["sha256"] != digest(png))
    subject = dict(operation_id=asset, resource=episode, version=version, issue_id=issue["id"],
                   project_id=project["id"], workspace_id=ws, cover=cover,
                   previous_index=digest(prior) if prior else None)
    if mode == "plan":
        return [subject]
    check(mode == "apply")
    execution = guard.operation(ACTION, subject, project["id"])
    rule, = [r for r in rules if execution in r.get("executions", [])]
    check(rule["purpose"] == "episode_cover_only" and rule["id"].startswith("native_"))
    selected = dict(cover, approval_comment_id=_native_id(rule["authorization_source"]),
                    quality_review_comment_id=_native_id(rule["review_ref"]["id"]))
    data = dict(schema="episode-assembly-inputs/v1", issue_id=issue["id"], episode=episode,
                cover=selected, package_args=package_args(selected))
    print("cover.adopt execution " + execution, file=sys.stderr, flush=True)
    def effect(current, source_id, review_id):
        check((current, source_id, review_id) == (execution, selected["approval_comment_id"],
                                                  selected["quality_review_comment_id"]))
        return publish(folder, actor, episode, prior, data, png)

    result = guard.run_attested(ACTION, subject, effect, context=context)
    return dict(status="indexed", index_sha=result, execution=execution)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "apply"))
    for field in ("episode", "version", "comment", "asset"):
        parser.add_argument(field)
    args = parser.parse_args()
    check(os.name == "nt")
    import guard_writer
    print(json.dumps(run(**vars(args), guard=guard_writer)))
