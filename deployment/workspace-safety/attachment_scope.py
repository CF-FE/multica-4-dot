"""Windows DSH worktree reader. No shell, external output paths or active content."""
import argparse
import base64
import csv
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
from run_scope import Stop, identity, isolated_env, native, plain, require, uid

LIMIT = 2 * 1024 * 1024
MARK = "ATTACHMENTS/1 "
HASH = re.compile("[0-9a-f]{64}")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "duplicate_key")
    return result


def loads(raw):
    return json.loads(raw, object_pairs_hook=unique)


def filename(name):
    require(isinstance(name, str) and re.fullmatch(r"[\w-][\w.-]{0,125}\.(json|tsv|csv)", name, re.ASCII)
            and not re.fullmatch("CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]", name.split(".")[0], re.I),
            "invalid_name")
    return name


def context(policy, cwd, issue):
    # Never take a target root, alternate CLI or session token from a caller.
    base = Path.home() / policy["workspaces"]
    require(cwd.name == "worktree" and cwd.parent.parent.parent == base
            and plain(cwd).resolve(strict=True) == cwd, "wrong_root")
    task = uid(loads(plain(cwd.parent / ".task_owner").read_bytes())["task_id"])
    env = dict(os.environ)
    for k, v in (("MULTICA_TASK_ID", task), ("MULTICA_AGENT_ID", policy["agent"]),
                 ("MULTICA_WORKSPACE_ID", policy["workspace"])):
        require(env.setdefault(k, v) == v, "foreign_identity")
    require(Path(env.setdefault("MULTICA_TASK_WORKSPACES_ROOT", str(base))) == base, "foreign_root")
    ctx = identity(cwd, env)
    require(ctx["issue_id"] == uid(issue), "wrong_issue")
    return ctx


def live(ctx, policy, read, *, comments=False):
    runs = read("issue", "runs", ctx["issue_id"])
    mine = [r for r in runs if r["agent_id"] == ctx["agent_id"]]
    if comments:
        # Comment-only follow-ups do not reopen the first-run attachment grant.
        current, = [r for r in mine if r["id"] == ctx["id"]]
        require(all(r["id"] == ctx["id"] or (r.get("trigger_comment_id") != current["trigger_comment_id"]
                    and r["status"] in ("completed", "cancelled", "failed", "canceled")
                    and (not r.get("work_dir") or Path(r["work_dir"]) != ctx["cwd"])) for r in mine),
                "prior_comment_or_worktree")
        mine = [current]
    require(len(mine) == 1 and all(mine[0][k] == ctx[k] for k in
            ("workspace_id", "issue_id", "agent_id", "id")) and mine[0]["status"] == "running"
            and mine[0]["runtime_id"] == policy["runtime"] and mine[0]["kind"] == "comment"
            and (not mine[0].get("work_dir") or Path(mine[0]["work_dir"]) == ctx["cwd"]),
            "foreign_or_reused_run")
    return uid(mine[0]["trigger_comment_id"])


def delegation(ctx, policy, read, project, marker=MARK):
    trigger = live(ctx, policy, read, comments=marker in ("COMMENTS/1 ", "PUBLISHER/1 "))
    here = read("issue", "get", ctx["issue_id"])
    require(here["workspace_id"] == ctx["workspace_id"] and here["project_id"] == uid(project)
            and here["id"] == ctx["issue_id"] and not here.get("archived_at"), "wrong_project")
    pr = read("project", "get", project)
    require(pr["workspace_id"] == ctx["workspace_id"] and pr["id"] == project
            and not pr.get("archived_at"), "inactive_project")
    roots = [r for r in read("project", "resource", "list", project)
             if r["resource_type"] == "local_directory" and r["resource_ref"].get("daemon_id") == policy["daemon"]]
    require(len(roots) == 1 and roots[0]["workspace_id"] == ctx["workspace_id"]
            and roots[0]["project_id"] == project and roots[0]["resource_ref"]["execution_mode"] == "worktree",
            "unbound_worktree")
    comments = read("issue", "comment", "list", here["id"], "--thread", trigger, "--full")
    msg, = [c for c in comments if c["id"] == trigger]
    author = msg["author_type"], msg["author_id"]
    require(msg["issue_id"] == here["id"] and msg["revision"] == 1 and not msg.get("deleted_at")
            and not msg.get("content_truncated") and author[1] != ctx["agent_id"]
            and author in ((pr["lead_type"], pr["lead_id"]), ("member", policy["maintainer"])),
            "invalid_delegation")
    line, = [s for s in msg["content"].splitlines() if s.startswith((MARK, "COMMENTS/1 ", "PUBLISHER/1 "))]
    require(line.startswith(marker), "wrong_mode")
    spec = loads(line[len(marker):])
    require(spec["agent"] == ctx["agent_id"] and spec["project"] == project
            and spec["issue"] == here["id"] and 0 < len(spec["items"]) <= 12, "wrong_delegation")
    return trigger, here, spec


def item_spec(ctx, read, project, trigger, here, spec, item):
    record = spec["items"][uid(item)]
    expected = record["sha256"]
    require(HASH.fullmatch(expected), "missing_pin")
    source_id = uid(record["issue"])
    source = here if source_id == here["id"] else read("issue", "get", source_id)
    require(source["workspace_id"] == ctx["workspace_id"] and source["id"] == source_id
            and source["project_id"] == project and not source.get("archived_at"), "foreign_source")
    meta, = [a for a in source["attachments"] if a["id"] == item]
    require(meta["workspace_id"] == ctx["workspace_id"] and meta["issue_id"] == source_id
            and meta.get("comment_id") == record["comment"] and type(meta["size_bytes"]) is int
            and 0 < meta["size_bytes"] <= LIMIT, "invalid_attachment")
    return trigger, filename(meta["filename"]), meta["size_bytes"], expected, record.get("preview") is True


def grant(ctx, policy, read, project, item):
    return item_spec(ctx, read, project, *delegation(ctx, policy, read, project), item)


def audit_plan(ctx, policy, read, project):
    trigger, here, spec = delegation(ctx, policy, read, project)
    rule = spec.get("audit")
    require(isinstance(rule, dict) and isinstance(spec["items"], dict), "audit_not_granted")
    if rule.get("profile") == "rows-v1":
        require(len(spec["items"]) == 2 and set(rule) == {"profile", "key"}
                and isinstance(rule["key"], str) and 0 < len(rule["key"]) <= 128, "bad_row_rule")
    else:
        require(rule == {"profile": "voice-index-v1"} and len(spec["items"]) == 7, "bad_profile")
    items = {item: item_spec(ctx, read, project, trigger, here, spec, item)
             for item in spec["items"]}
    require(all(v[4] for v in items.values()), "content_not_granted")
    names = {v[1].lower() for v in items.values()}
    require(len(names) == len(items) and sum(v[2] for v in items.values()) <= LIMIT, "bad_batch")
    return trigger, rule, items


@contextmanager
def locked(path, writable=False):
    """Create a new file, deny read/delete sharing, and clear it before releasing the handle."""
    import win32file
    import msvcrt
    handle = win32file.CreateFile(str(path), 0xc0000000, 2 if writable else 0, None, 1, 0x100, None)
    fd = msvcrt.open_osfhandle(handle.Detach(), os.O_RDWR | os.O_BINARY)
    with os.fdopen(fd, "r+b", buffering=0) as f:
        try:
            check_file(path, f)
            yield f
        finally:
            f.truncate(0)


def check_file(path, stream):
    info = plain(path).stat()
    require(info.st_nlink == 1 and os.path.samestat(info, os.fstat(stream.fileno()))
            and path.resolve(strict=True) == path, "foreign_file")


def check_child(cwd, folder):
    require(Path.cwd() == cwd and plain(folder).resolve(strict=True) == folder
            and folder.parent == cwd and folder.name.startswith(".review-")
            and all(Path(os.environ[k]) == folder for k in ("TEMP","TMP","TMPDIR"))
            and Path(tempfile.gettempdir()) == folder, "child_scope")
    buf = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetTempPathW(len(buf), buf)
    require(0 < n < len(buf) and Path(buf.value) == folder, "win32_temp")
    return sha(str(folder).encode())


def parse(name, raw):
    require(0 < len(raw) <= LIMIT, "oversize")
    text = raw.decode("utf-8-sig")
    if filename(name).endswith(".json"):
        value = loads(text)
        require(isinstance(value, (list, dict)), "expected_collection")
    else:
        reader = csv.reader(io.StringIO(text,newline=""), delimiter="\t" if name.endswith(".tsv") else ",", strict=True)
        cols = next(reader)
        require(cols and all(cols) and len(set(cols)) == len(cols) <= 128, "invalid_header")
        value = []
        for row in reader:
            require(len(row) == len(cols) and len(value) < 50000, "invalid_table")
            value.append(row)
        return len(value), text.encode()
    return len(value), json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",",":")).encode()


def child(args):
    # Parser receives only stdin and a minimal environment. No attachment is imported or executed.
    _, name, root = args
    key = check_child(Path(root), Path(os.environ["TEMP"]))
    raw = sys.stdin.buffer.read(LIMIT+1)
    count, data = parse(name,raw)
    sys.stdout.buffer.write((key+" "+str(count)+" "+sha(raw)+"\n").encode()+data)


def audit_child(root):
    from attachment_checks import compare
    from audio_evidence import AudioError
    key = check_child(Path(root), Path(os.environ["TEMP"]))
    payload = sys.stdin.buffer.read(2 * LIMIT + 1)
    require(len(payload) <= 2 * LIMIT, "oversize")
    batch = loads(payload)
    files = {filename(k): base64.b64decode(v, validate=True) for k, v in batch["files"].items()}
    try:
        counts = [parse(name, raw)[0] for name, raw in files.items()]
        result = compare(batch["project"], batch["rule"], files)
        report = dict(counts=counts, result=result)
    except (Stop, AudioError) as err:
        reason = str(err)
        report = dict(stopped=reason if re.fullmatch("[a-z_0-9]{1,64}", reason) else "invalid_data")
    except (ValueError, IndexError, TypeError, KeyError, StopIteration, AttributeError, csv.Error):
        report = dict(stopped="invalid_structure")
    print(json.dumps(dict(temp=key, payload=sha(payload), **report), separators=(",", ":")))


def audit_batch(ctx, project, plan):
    trigger, rule, items = plan
    folder, cwd = ctx["temp"], ctx["cwd"]
    files = {}
    for item, (_, name, size, pin, _) in items.items():
        path = folder / name
        with locked(path, True) as stream:
            data = download(ctx, item, name, size, pin, stream)
            files[name] = base64.b64encode(data).decode("ascii")
        require(path.stat().st_size == 0, "file_still_present")
    payload = json.dumps(dict(project=project, rule=rule, files=files)).encode()
    env = isolated_env(folder)
    result = subprocess.run([sys.executable, "-IB", str(Path(__file__).resolve()), "_audit", str(cwd)],
                            cwd=cwd, env={k: env[k] for k in ("TEMP","TMP","TMPDIR","SYSTEMROOT","USERPROFILE")},
                            input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=45)
    require(result.returncode == 0 and len(result.stdout) <= 3072, "audit_failed")
    answer = loads(result.stdout)
    require(answer.pop("temp") == sha(str(folder).encode()) and answer.pop("payload") == sha(payload),
            "audit_mismatch")
    return dict(answer, profile=rule["profile"], trigger=trigger, files=len(items),
                plan_sha256=sha(json.dumps(plan, sort_keys=True).encode()), temp_sha256=sha(str(folder).encode()))


def download(ctx, item, name, size, pin, stream):
    folder, cwd = ctx["temp"], ctx["cwd"]
    path = folder/name
    exe = Path(os.environ["MULTICA_CLI_PATH"])
    require(exe == Path.home()/".multica/bin/multica.exe" and plain(exe).resolve(strict=True) == exe
            and os.environ.get("MULTICA_TOKEN"), "native_cli_required")
    # Relative destination and the returned absolute CLI path check the actual working directory.
    out = subprocess.run([str(exe),"--workspace-id",ctx["workspace_id"],"attachment","download",
                          item,"-o",folder.name], cwd=cwd, env=isolated_env(folder),
                         stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=65)
    if out.returncode:
        # No URLs, filenames or CLI response bodies in diagnostics.
        for marker, reason in ((b"unknown flag","download_flag"),(b"403","download_denied"),
                               (b"failed to write","download_write"),(b"404","download_missing"),
                               (b"access is denied","download_access"),(b"used by another","download_sharing")):
            if marker in out.stderr.lower():
                raise Stop(reason)
        raise Stop("download_failed")
    receipt = loads(out.stdout)
    require(receipt["id"] == item and receipt["filename"] == name and Path(receipt["path"]) == path,
            "foreign_download")
    check_file(path, stream)
    stream.seek(0)
    data = stream.read(LIMIT+1)
    require(len(data)==size and sha(data)==pin, "attachment_mismatch")
    return data


def process(ctx, item, spec, offset, witness=None):
    _, name, size, pin, preview = spec
    folder,cwd = ctx["temp"],ctx["cwd"]
    require(offset is None or (preview and 0 <= offset < 8*LIMIT), "preview_not_granted")
    env = isolated_env(folder)
    parser_env = {k:env[k] for k in ("TEMP","TMP","TMPDIR","SYSTEMROOT","USERPROFILE")}
    spill = folder/"parsed.out"
    with locked(folder/name,True) as inp, locked(spill) as out:
        data = download(ctx,item,name,size,pin,inp)
        result = subprocess.run([sys.executable,"-IB",str(Path(__file__).resolve()),"_parse",name,str(cwd)],
                                cwd=cwd,env=parser_env,input=data,stdout=out,stderr=subprocess.DEVNULL,timeout=35)
        require(result.returncode==0,"parse_failed")
        check_file(spill,out)
        out.seek(0)
        key, count, original = out.readline(192).decode().split()
        raw = out.read(8*LIMIT+1)
        require(key==sha(str(folder).encode()) and original==pin and 0<len(raw)<=8*LIMIT,"spill_mismatch")
        answer = dict(sha256=pin,bytes=size,records=int(count),output_bytes=len(raw),
                      output_sha256=sha(raw),temp_sha256=key)
        if offset is not None:
            text = raw.decode()
            require(offset < len(text),"invalid_offset")
            answer.update(page=text[offset:offset+640],next_offset=offset+640 if offset+640<len(text) else None)
        if witness:
            witness(ctx,answer)
    require((folder/name).stat().st_size == spill.stat().st_size == 0, "file_still_present")
    return answer


def run_audit(ctx, policy, read, args, download_env):
    plan = audit_plan(ctx, policy, read, args.project)
    answer = audit_batch(ctx, args.project, plan)
    require(plan == audit_plan(ctx, policy, read, args.project)
            and context(policy, ctx["cwd"], args.issue) == {k:v for k,v in ctx.items() if k!="temp"}
            and answer["temp_sha256"] == download_env, "changed_binding")
    if "stopped" in answer:
        raise Stop(answer["stopped"])
    return dict(answer, run=ctx["id"], agent=ctx["agent_id"], issue=ctx["issue_id"],
                project=args.project, worktree=True, cleared=True, decision="review_required")


def comment_page(ctx, policy, read, args, key):
    ref = uid(args.comment)
    require(args.attachment == "comment" and args.offset is not None and args.offset >= 0, "comment_only")
    trigger, here, spec = delegation(ctx, policy, read, args.project, "COMMENTS/1 ")
    record = spec["items"][ref]
    source = uid(record["issue"])
    require(record.get("thread") is True and HASH.fullmatch(record["sha256"]), "thread_not_granted")
    card = here if source == here["id"] else read("issue","get",source)
    require(card["id"] == source and card["workspace_id"] == ctx["workspace_id"]
            and card["project_id"] == args.project and not card.get("archived_at"), "foreign_source")
    thread = read("issue","comment","list",source,"--thread",ref,"--full")
    msg, = [x for x in thread if x["id"] == ref]
    body = msg["content"]
    require(msg["issue_id"] == source and not msg.get("deleted_at") and not msg.get("content_truncated")
            and type(record["revision"]) is int and msg["revision"] == record["revision"]
            and sha(body.encode()) == record["sha256"] and args.offset < len(body), "comment_changed")
    again, _, renewed = delegation(ctx, policy, read, args.project, "COMMENTS/1 ")
    require(trigger == again and renewed == spec
            and context(policy, ctx["cwd"], args.issue) == {k:v for k,v in ctx.items() if k!="temp"},
            "changed_binding")
    answer = dict(run=ctx["id"], trigger=trigger, issue=source, comment=ref, author=uid(msg["author_id"]),
                  revision=msg["revision"], sha256=record["sha256"], temp_sha256=key, offset=args.offset,
                  length=len(body), worktree=True)
    end = min(len(body), args.offset + 640)
    while end > args.offset:
        answer.update(page=body[args.offset:end], next_offset=end if end < len(body) else None)
        if len(json.dumps(answer,separators=(",",":"))) <= 2800:
            return answer
        end = args.offset + (end - args.offset) // 2
    raise Stop("page_overflow")


def run(args, witness=None):
    require(os.name=="nt" and sys.flags.isolated and sys.dont_write_bytecode
            and tempfile._os is not os, "require_dsh_tempfile")
    policy=loads((HERE/"binding.json").read_bytes())
    cwd = Path.cwd()
    ctx = context(policy,cwd,args.issue)
    # Windows tempfile retries access denied like a name collision.
    tempfile.TMP_MAX = 4
    ctx["temp"] = Path(tempfile.mkdtemp(prefix=".review-",dir=cwd))
    require(plain(ctx["temp"]).resolve(strict=True)==ctx["temp"], "redirected_temp")
    for k in ("TMPDIR","TEMP","TMP"):
        os.environ[k] = str(ctx["temp"])
    tempfile.tempdir = None
    download_env = check_child(cwd,ctx["temp"])
    def read(*parts):
        return native(ctx,*parts)
    if args.comment:
        require(witness is None, "comment_only")
        return comment_page(ctx, policy, read, args, download_env)
    if args.attachment == "audit":
        require(args.offset is None and witness is None, "audit_only")
        return run_audit(ctx, policy, read, args, download_env)
    spec = grant(ctx,policy,read,args.project,args.attachment)
    answer = process(ctx,args.attachment,spec,args.offset,witness)
    require(spec == grant(ctx,policy,read,args.project,args.attachment)
            and context(policy,cwd,args.issue)=={k:v for k,v in ctx.items() if k!="temp"}, "changed_binding")
    require(answer["temp_sha256"] == download_env, "temp_changed")
    return dict(answer,run=ctx["id"],agent=ctx["agent_id"],issue=ctx["issue_id"],cli_temp=download_env,
                trigger=spec[0],attachment=args.attachment,worktree=True,cleared=True)


def arguments():
    parser=argparse.ArgumentParser()
    parser.add_argument("project")
    parser.add_argument("issue")
    parser.add_argument("attachment")
    parser.add_argument("--offset",type=int)
    parser.add_argument("--comment")
    return parser.parse_args()


if __name__=="__main__":
    try:
        if sys.argv[1:2]==["_parse"]:
            child(sys.argv[1:])
        elif sys.argv[1:2]==["_audit"]:
            audit_child(sys.argv[2])
        else:
            print(json.dumps(run(arguments()),separators=(",",":")))
    except (Stop, OSError, KeyError, ValueError, TypeError, AttributeError, csv.Error, StopIteration,
            OverflowError, RecursionError, subprocess.SubprocessError) as e:
        print("STOP", str(e) if isinstance(e,Stop) else type(e).__name__,getattr(e,"winerror",None))
        sys.exit(1)
