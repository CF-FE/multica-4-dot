"""First-run checks and bounded, read-only metadata operations for Multica Workers.

Invoke with Python -IB. Only the child environment changes. Never execute a
caller-supplied shell command or forward native CLI output to the agent.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import subprocess
import sys
import tempfile
from uuid import UUID


class Stop(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise Stop(reason)


def uid(value):
    require(isinstance(value, str) and str(UUID(value)) == value and UUID(value).int, "invalid_id")
    return value


def plain(path):
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and
            not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
            "redirected_path")
    return path


def identity(cwd, env):
    task, ws, agent = (uid(env[k]) for k in ("MULTICA_TASK_ID", "MULTICA_WORKSPACE_ID", "MULTICA_AGENT_ID"))
    base = Path(env["MULTICA_TASK_WORKSPACES_ROOT"])
    root = cwd.parent
    require(base.is_absolute() and root.parent.parent == base and cwd.name in ("worktree", "workdir")
            and root.name.endswith("-" + task[-12:]) and root.parent.name.endswith("-" + ws[-12:]),
            "unexpected_run_directory")
    for path in (base, root.parent, root, cwd):
        plain(path)
    require(cwd.resolve(strict=True) == cwd, "aliased_directory")
    owner = json.loads(plain(root / ".task_owner").read_bytes())
    meta = json.loads(plain(root / ".managed_env.json").read_bytes())
    require(owner.get("task_id") == task and owner.get("workspace_id") == ws
            and meta.get("managed_by") == "multica-daemon-managed-env"
            and meta.get("workspace_id") == ws and meta.get("agent_id") == agent, "owner_mismatch")
    return dict(id=task, workspace_id=ws, agent_id=agent, issue_id=uid(meta.get("issue_id")), cwd=cwd)


def scratch(cwd):
    folder = cwd / (".run-" + secrets.token_hex(8))
    folder.mkdir(mode=0o700)
    require(plain(folder).resolve(strict=True) == folder, "redirected_temp")
    return folder


def isolated_env(folder):
    return dict(os.environ, TMPDIR=str(folder), TMP=str(folder), TEMP=str(folder))


PAYLOAD = b"isolated-probe\n" * 8192


def child_probe():
    target = Path(os.environ["TMPDIR"])
    require(target.parent == Path.cwd() and target.name.startswith(".run-")
            and plain(target).resolve(strict=True) == target, "child_cwd")
    require(all(Path(os.environ[k]) == target for k in ("TMP", "TEMP"))
            and Path(tempfile.gettempdir()) == target, "child_temp")
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        require(0 < ctypes.windll.kernel32.GetTempPathW(len(buf), buf) < len(buf)
                and Path(buf.value) == target, "win32_temp")
    sys.stdout.buffer.write(PAYLOAD)


def capture(folder, args, limit=256 * 1024):
    # Only synthetic probes use disk spill. No business text in the file.
    with (folder / "stdout").open("xb+") as out:
        result = subprocess.run(args, cwd=folder.parent, env=isolated_env(folder),
                                stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL,
                                timeout=15, shell=False)
        require(result.returncode == 0, "child_failed")
        out.seek(0)
        data = out.read(limit + 1)
        require(len(data) <= limit, "oversize")
        return data


def native(ctx, *args):
    exe = Path(os.environ["MULTICA_CLI_PATH"])
    require(exe == Path.home() / ".multica" / "bin" / "multica.exe"
            and plain(exe).resolve(strict=True) == exe and os.environ.get("MULTICA_TOKEN"),
            "unexpected_cli_or_missing_run_identity")
    r = subprocess.run([str(exe), "--workspace-id", ctx["workspace_id"], *args, "--output", "json"],
                       cwd=ctx["cwd"], env=isolated_env(ctx["temp"]), stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25, shell=False)
    require(r.returncode == 0, "cli_" + args[1] + "_failed")
    require(len(r.stdout) <= 8 << 20, "native_result_too_large")
    return json.loads(r.stdout)


def check_run(ctx, runs):
    mine = [r for r in runs if r["agent_id"] == ctx["agent_id"]]
    require(len(mine) == 1, "require_first_run_on_issue")
    current = mine[0]
    require(all(current[k] == ctx[k] for k in ("workspace_id", "agent_id", "issue_id", "id"))
            and current["status"] == "running", "inactive_or_foreign_run")
    # The live queue omits work_dir until finalization. While active the
    # daemon's task_owner and managed_env bind the real cwd to this Run.
    if "work_dir" in current:
        require(Path(current["work_dir"]) == ctx["cwd"], "reported_directory_mismatch")


def reference(ctx, issue, comment, *, thread=False):
    # Both identifiers are explicit. Never inspect attachments or print a comment body.
    here = native(ctx, "issue", "get", ctx["issue_id"])
    source = native(ctx, "issue", "get", uid(issue))
    require(here["id"] == ctx["issue_id"] and source["id"] == issue
            and here["workspace_id"] == source["workspace_id"] == ctx["workspace_id"]
            and uid(here["project_id"]) == source["project_id"], "different_project")
    # Native --thread resolves a reply to its root. Never widen a missing
    # root match to the entire thread on behalf of the caller.
    flags = () if thread else ("--tail", "0")
    records = native(ctx, "issue", "comment", "list", issue, "--thread", uid(comment), *flags)
    if not thread:
        require(len(records) == 1 and not records[0].get("parent_id"), "unexpected_thread_scope")
    matches = [x for x in records if x["id"] == comment and x["issue_id"] == issue]
    require(len(matches) == 1, "record_unverified")
    item = matches[0]
    return dict(comment=uid(comment), author=uid(item["author_id"]), revision=int(item["revision"]),
                source_run=uid(item["source_task_id"]) if item.get("source_task_id") else None,
                attachments=len(item.get("attachments") or []))


def main(args):
    if args == ["_probe"]:
        child_probe()
        return
    require(args == ["probe"] or (len(args) == 3 and args[0] in ("reference", "thread-reference")
            and uid(args[1]) and uid(args[2])), "usage_probe_or_reference_issueUUID_commentUUID")
    ctx = identity(Path.cwd(), os.environ)
    ctx["temp"] = scratch(ctx["cwd"])
    test = capture(ctx["temp"], [sys.executable, "-IBS", str(Path(__file__).resolve()), "_probe"])
    require(test == PAYLOAD, "probe_mismatch")
    check_run(ctx, native(ctx, "issue", "runs", ctx["issue_id"]))
    result = dict(run=ctx["id"], agent=ctx["agent_id"], issue=ctx["issue_id"],
                  directory=ctx["cwd"].name, first_run=True, child_temp=True,
                  spill_bytes=len(test), spill_sha256=hashlib.sha256(test).hexdigest())
    if args[0] != "probe":
        result.update(reference(ctx, *args[1:], thread=args[0] == "thread-reference"))
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyError as e:
        print("STOP missing_field", e.args[0])
        sys.exit(1)
    except (Stop, OSError, ValueError, TypeError, AttributeError, subprocess.SubprocessError) as e:
        print("STOP", str(e) if isinstance(e, Stop) else type(e).__name__)
        sys.exit(1)
