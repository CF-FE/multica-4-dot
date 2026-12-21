"""Freeze one authoritative, already uploaded script. No production or release."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
from tempfile import mkdtemp

sys.path.insert(0, str(Path(__file__).resolve().parent))
import guard_writer as native_guard

# The decision loop substitutes a scope-bound writer here. Never unwrap it.
guard = native_guard

ACTION = "artifact.freeze"
PURPOSE = "internal_script_freeze"


def require(ok):
    if not ok:
        raise PermissionError("unverified freeze evidence or scope")


def native(actor, token, *args):
    require(guard.native_identity() == (actor["task"], token))
    env = dict(os.environ, MULTICA_TOKEN=token, MULTICA_TASK_ID=actor["task"])
    cli = os.environ["MULTICA_CLI_PATH"]
    require(Path(cli).is_absolute())
    # The download command returns JSON directly and rejects --output.
    output = [] if args[:2] == ("attachment", "download") else ["--output", "json"]
    result = subprocess.run([cli, "--workspace-id", actor["workspace"], *output, *args],
                            env=env, capture_output=True, check=True, timeout=60)
    return json.loads(result.stdout)


def verify_download(actor, read, meta, expected):
    # A resumed Run can reuse a workdir. Verify the daemon's issue/agent
    # marker and allocate a fresh private child for this verified task.
    root = Path.cwd()
    marker = root / ".multica" / "daemon_task_context.json"
    require(guard.valid_uuid(actor["task"]) and root != root.parent
            and marker.resolve(strict=True) == marker and marker.is_file())
    context = json.loads(marker.read_bytes())
    require(context["managed_by"] == "multica-daemon-task"
            and context["issue_id"] == actor["issue"] and context["agent_id"] == actor["agent"])
    folder = Path(mkdtemp(prefix=f'.freeze-{actor["task"]}-', dir=root))
    require(folder.parent == root and folder.resolve(strict=True) == folder)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        original = os.fstat(directory)
        require(original.st_uid == os.getuid() and stat.S_IMODE(original.st_mode) == 0o700
                and not os.listdir(directory))
        saved = read("attachment", "download", meta["id"], "-o", str(folder))
        name, = os.listdir(directory)
        path = folder / name
        size = meta["size_bytes"]
        require(saved["id"] == meta["id"] and saved["filename"] == name == meta["filename"]
                and saved["path"] == str(path) and str(saved["size"]) == str(size)
                and path.resolve(strict=True) == path and os.path.samestat(original, folder.lstat()))
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size == size)
            data = stream.read(size + 1)
            require(len(data) == size and sha256(data).hexdigest() == expected)
        # Never clean up by a path supplied by the CLI or recursively remove
        # unexpected material. Retain failed downloads for reconciliation.
        require(os.listdir(directory) == [name] and os.path.samestat(original, folder.lstat())
                and os.path.samestat(info, os.stat(name, dir_fd=directory, follow_symlinks=False)))
        os.unlink(name, dir_fd=directory)
        require(os.path.samestat(original, folder.lstat()))
        folder.rmdir()
    finally:
        os.close(directory)


def inspect(actor, read, subject, attachment_comment):
    ws, issue, project, agent = (actor[k] for k in ("workspace","issue","project","agent"))
    card, team = read("issue","get",issue), read("project","get",project)
    require(team["workspace_id"] == card["workspace_id"] == ws and card["id"] == issue
            and team["id"] == card["project_id"] == project
            and team["lead_type"] == card["assignee_type"] == "agent"
            and team["lead_id"] == card["assignee_id"] == agent
            and not card.get("archived_at") and not team.get("archived_at")
            and card["status_category"] == "in_progress")
    notes = read("issue","comment","list",issue,"--thread",subject["parent_id"],"--full")
    rows = {n["id"]:n for n in notes}
    require(len(rows) == len(notes))
    parent = rows[subject["parent_id"]]
    require(parent["type"] == "comment" and parent["issue_id"] == issue
            and parent["revision"] == 1 and not parent.get("deleted_at"))
    attachment = subject["resource"]
    candidates = notes
    if attachment_comment:
        if attachment_comment not in rows:
            branch = read("issue","comment","list",issue,"--thread",attachment_comment,"--full")
            candidates = [r for r in branch if r["id"] == attachment_comment]
        else:
            candidates = [rows[attachment_comment]]
    (row, meta), = [(r,m) for r in candidates for m in r.get("attachments") or [] if m["id"] == attachment]
    require(row["issue_id"] == meta["issue_id"] == issue and meta["workspace_id"] == ws
            and row["type"] == "comment" and row["revision"] == 1 and not row.get("deleted_at")
            and row["id"] == meta["comment_id"] and row["author_id"] == meta["uploader_id"]
            and row["author_type"] == meta["uploader_type"]
            and type(meta["size_bytes"]) is int and 0 < meta["size_bytes"] <= 8_388_608)
    verify_download(actor, read, meta, subject["version"])
    return notes


def route(actor, read, subject, execution):
    """Bind a write to the real Run, never change an operation to suit a reply route."""
    issue = actor["issue"]
    run, = [r for r in read("issue","runs",issue,"--active") if r["id"] == actor["task"]]
    kind, trigger = run["kind"], run.get("trigger_comment_id")
    require(run["agent_id"] == actor["agent"] and run["workspace_id"] == actor["workspace"]
            and run["issue_id"] == issue and run["status"] == "running" and not run.get("restricted")
            and ((kind == "direct" and not trigger)
                 or (kind == "comment" and trigger == subject["parent_id"])))
    rows = read("issue","comment","list",issue,"--full")
    require(isinstance(rows,list) and rows)
    questions = []
    for row in rows:
        require(row["issue_id"] == issue and not any(row.get(k) for k in
                ("restricted","content_truncated","thread_folded","folded_count")))
        body = row.get("content") or ""
        if body.startswith("SCRIPT-FREEZE/1 "):
            require("负责人冻结台本 "+subject["script_version"]+"，" not in body
                    and execution not in body)
        prefix = "是否同意以下限定授权？\nAUTHZ-REQUEST/1 "
        if body.startswith(prefix):
            doc = json.loads(body[len(prefix):])
            if doc["action"] == ACTION and any(x["operation_id"] == subject["operation_id"]
                                                for x in doc["subjects"]):
                require(not row.get("parent_id") and not row.get("deleted_at")
                        and doc["subjects"] == [subject] and doc["executions"] == [execution]
                        and doc["agent"] == actor["agent"] and doc["purpose"] == PURPOSE
                        and doc["issue"] == issue and doc["workspace"] == actor["workspace"]
                        and doc["project"] == actor["project"] and doc["max_uses"] == 1
                        and doc["candidate"] == sha256(native_guard.canonical([execution])).hexdigest())
                questions.append(row["id"])
    require(len(questions) <= 1)
    return questions, rows


def run(mode, parent, attachment, sha, version, attachment_comment=None):
    require(attachment_comment is None or guard.valid_uuid(attachment_comment))
    require(mode in ("plan","check","freeze","receipt") and guard.valid_uuid(parent) and guard.valid_uuid(attachment)
            and guard.valid_hash(sha) and re.fullmatch("[A-Za-z0-9_.-]{1,64}",version))
    context = guard.resolve(ACTION)
    actor, token, rules = context
    issue = actor["issue"]
    subject = dict(operation_id=f"script-freeze/{issue}/{version}", resource=attachment, version=sha,
                   workspace_id=actor["workspace"], project_id=actor["project"], issue_id=issue,
                   parent_id=parent, purpose=PURPOSE, script_version=version)
    execution = guard.operation(ACTION,subject,actor["project"])

    def read(*args):
        return native(actor,token,*args)

    if mode == "plan":
        inspect(actor,read,subject,attachment_comment)
        return [subject]
    if mode == "check":
        inspect(actor,read,subject,attachment_comment)
        questions, _ = route(actor,read,subject,execution)
        matches = [r for r in rules if r["action"]==ACTION and execution in r["executions"]]
        return dict(execution=execution, candidate=sha256(native_guard.canonical([execution])).hexdigest(),
                    question=questions[0] if questions else None, bindings=len(matches),
                    review_present=len(matches)==1 and bool(matches[0].get("review_ref")),
                    reply_route=True, execution_permitted=False)
    rule, = [r for r in rules if r["action"] == ACTION and execution in r["executions"]]
    require(rule["purpose"] == PURPOSE and rule["adapter"] == "external_effect")
    if mode == "freeze":
        inspect(actor,read,subject,attachment_comment)
    receipt = guard.request(token, dict(mode="receipt", task=actor["task"], scope=rule["id"], execution=execution))
    require(receipt["execution"] == execution and receipt["scope"] == rule["id"]
            and receipt["decision"] == rule["decision_id"] and receipt["action"] == ACTION)
    source = rule["authorization_source"]
    refs = receipt.get("refs") or []
    review = refs[0] if len(refs)==1 else (rule.get("review_ref") or {}).get("id")
    if not review:
        return dict(execution=execution,comment=None,guard_status=receipt["status"],
                    review_missing=True,execution_permitted=False)
    require(guard.valid_uuid(source) and guard.valid_uuid(review))
    marker = "SCRIPT-FREEZE/1 " + execution
    body = (f"{marker}\n负责人冻结台本 {version}，仅限内部制作输入。附件 {attachment}，SHA-256 {sha}。"
            f"批准 {source}，独审 {review}。不含领用、录音或发布许可。")

    def lookup(items, task):
        found = [n for n in items if marker in n.get("content","")]
        if not found:
            return None
        n, = found
        require(n["content"] == body and n["parent_id"] == parent and n["issue_id"] == issue
                and n["author_type"] == "agent" and n["author_id"] == actor["agent"]
                and n["source_task_id"] == task and n["revision"] == 1 and not n.get("deleted_at"))
        return n["id"]

    notes = read("issue","comment","list",issue,"--thread",parent,"--full")
    existing = lookup(notes,receipt.get("task"))
    if mode == "receipt" or existing or receipt["status"] not in ("not_registered","expired"):
        return dict(execution=execution, comment=existing, guard_status=receipt["status"])

    require(not receipt.get("used") and (rule.get("review_ref") or {}).get("id")==review)

    def recheck(cfg, operation):
        require(cfg == rule and operation == execution)
        questions, rows = route(actor,read,subject,execution)
        require(len(questions)==1)
        answer, = [row for row in rows if row["id"] == source]
        require(answer.get("parent_id")==questions[0] and answer.get("author_type")=="member"
                and not answer.get("deleted_at"))
        require(not lookup(inspect(actor,read,subject,attachment_comment),actor["task"]))

    def post(operation, approval, independent):
        require((operation,approval,independent) == (execution,source,review))
        recheck(rule, operation)
        read("issue","comment","add",issue,"--parent",parent,"--content",body,"--idempotency-key",execution)
        comment = lookup(read("issue","comment","list",issue,"--thread",subject["parent_id"],"--full"),actor["task"])
        require(comment)
        return dict(execution=execution,comment=comment)

    if guard is native_guard:
        # Keep the shared client byte-identical to the deployed role package.
        require(ACTION == "artifact.freeze")
        return guard._execute(ACTION,subject,None,post,context=context,attested=True,recheck=recheck)
    return guard.run_attested(ACTION, subject, post, context=context, recheck=recheck)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("plan","check","receipt","freeze"))
    parser.add_argument("--attachment-comment", help="original attachment comment if on another branch")
    for name in ("parent","attachment","sha","version"):
        parser.add_argument("--"+name, required=True)
    try:
        print(json.dumps(run(**vars(parser.parse_args()))))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        sys.exit("Freeze unconfirmed. Reconcile via receipt with the original inputs.")
