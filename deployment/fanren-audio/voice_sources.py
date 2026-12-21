"""Independent release pins and fresh source checks. No claims, tickets or approvals."""
import os
from pathlib import Path
import subprocess
import tempfile

from first_episode import canonical, digest, load, require, uuid


PINS = {
    "01a29102-9ef6-7976-830f-79c2f0d475af": (
        "first-179.sources.json", "74befd2e3f63832a0b29d0763bada16e29e470eb0d8431b0fa9facf6cf8b8d37"),
}
STOP = "/note\n\nVOICE-STOP/1 "


def policy(spec, issue):
    require(spec.get("issue_id") == issue, "foreign voice issue")
    if issue not in PINS:
        return None
    name, sha = PINS[issue]
    file = Path(__file__).resolve().with_name(name)
    require(file.resolve(strict=True) == file and file.stat().st_nlink == 1, "foreign policy")
    rule = load(file.read_bytes())
    require(digest(canonical(rule)) == sha and rule["scope"]["issue_id"] == issue,
            "untrusted voice policy")
    for key, value in rule["scope"].items():
        require(spec.get(key) == value, "wrong registered scope")
    for key in ("voice_register", "catalog_writer", "catalog_mandate", "lead"):
        require(spec.get(key) == rule[key], "missing or changed registered source: "+key)
    return rule


def available(row):
    require(not any(row.get(k) for k in ("restricted", "deleted_at", "archived_at", "revoked_at",
            "revoked", "invalidated_at", "superseded_by", "conflict", "content_truncated",
            "thread_folded", "folded_count")), "source missing, stopped or ambiguous")


def download(spec, key, item):
    """Use the native grant only, in a new private child, never the caller's media path."""
    native = bool(os.environ.get("MULTICA_TASK_ID"))
    if native:
        require(os.environ["MULTICA_WORKSPACE_ID"] == spec["workspace_id"]
                and os.environ["MULTICA_AGENT_ID"] == spec["writer"], "foreign recording task")
        exe = os.environ["MULTICA_CLI_PATH"]
        root = Path.cwd()
        require(root.name in ("worktree", "workdir") and root.resolve(strict=True)==root
                and root.parent.name.endswith("-"+uuid(os.environ["MULTICA_TASK_ID"])[-12:]),
                "unverified worker temporary root")
    else:
        require(os.name == "posix", "Windows requires the assigned native task")
        exe, root = "multica", None
    name = item["filename"]
    require(Path(name).name == name and name not in ("", ".", ".."), "invalid source filename")
    with tempfile.TemporaryDirectory(dir=root) as path:
        folder = Path(path).resolve(strict=True)
        env = dict(os.environ, TEMP=str(folder), TMP=str(folder), TMPDIR=str(folder))
        raw = subprocess.check_output([exe, "--workspace-id", spec["workspace_id"],
                                       "attachment", "download", key, "-o", str(folder)],
                                      env=env, timeout=20, stderr=subprocess.DEVNULL)
        receipt = load(raw)
        file = folder/name
        require(receipt["id"] == key and Path(receipt["path"]).resolve(strict=True) == file
                and file.resolve(strict=True) == file and file.is_file() and file.stat().st_nlink == 1
                and file.stat().st_size == item["size_bytes"], "untrusted source download")
        return file.read_bytes()


def check_stops(issue, rows, roots, targets, *, preview):
    """Reconcile the full tree against independent per-root counts; retain no preview text."""
    def index(items):
        require(isinstance(items, list) and items, "missing stop coverage")
        result = {}
        for row in items:
            key = uuid(row["id"])
            require(key not in result and row["issue_id"] == issue and "parent_id" in row
                    and not any(row.get(k) for k in ("restricted","thread_folded","folded_count","deleted_at")),
                    "incomplete stop coverage")
            result[key] = row
        return result
    expected, actual = index(roots), index(rows)
    require({key for key,row in actual.items() if row["parent_id"] is None} == expected.keys(),
            "inconsistent thread roots")
    counts = dict.fromkeys(expected, 0)
    for key, row in actual.items():
        parent = row["parent_id"]
        visited = {key}
        while parent is not None:
            require(parent in actual and parent not in visited, "broken stop thread")
            visited.add(parent)
            key = parent
            parent = actual[parent]["parent_id"]
        counts[key] += 1
        body = row["content"]
        # --summary preserves the leading marker and canonical UUID. A shorter
        # clipped prefix cannot exclude a stop; never fall back to wider access.
        require(isinstance(body, str) and (not row.get("content_truncated") or
                (preview and len(body) > len(STOP)+36)), "incomplete stop prefix")
        if body.startswith(STOP):
            target = body[len(STOP):].split()
            require(target and uuid(target[0]) not in targets, "source stop or conflict")
    for key, root in expected.items():
        require(root["parent_id"] is None and type(root.get("reply_count")) is int
                and counts[key] == root["reply_count"]+1 and root["revision"] == actual[key]["revision"],
                "incomplete stop coverage")


def audit(spec, rule, doc, read, fetch=download, *, metadata_only=False):
    """One bounded read set per gate. Never reuse it for a later claim or generation."""
    checks = rule["checks"]
    require(checks and checks.keys() == doc["sources"].keys(), "incomplete source list")
    cards, threads, runs = {}, {}, {}
    targets = set(checks) | {spec["voice_register"]["comment"]}
    targets.update(x["comment_id"] for x in checks.values() if x["kind"] == "attachment")
    for key, pin in checks.items():
        issue = uuid(pin["issue_id"])
        if issue not in cards:
            card = cards[issue] = read("issue", "get", issue)
            available(card)
            require(card["id"] == issue and card["project_id"] == spec["project_id"]
                    and card["workspace_id"] == spec["workspace_id"], "foreign source card")
            preview = issue not in (spec["issue_id"], spec["catalog_mandate"]["issue"])
            flags = ("--summary",) if preview else ()
            rows = read("issue", "comment", "list", issue, "--full", *flags)
            roots = read("issue", "comment", "list", issue, "--roots-only", "--summary")
            check_stops(issue, rows, roots, targets, preview=preview)
            if not preview:
                threads[issue] = rows
        attachment = pin["kind"] == "attachment"
        require(attachment or pin["kind"] == "comment", "unknown source")
        comment = pin["comment_id"] if attachment else key
        if issue in threads:
            items = threads[issue]
        else:
            items = read("issue","comment","list",issue,"--thread",uuid(comment),"--full")
        row, = [x for x in items if x["id"] == comment and x["issue_id"] == issue]
        available(row)
        require(row.get("source_task_id") == pin["source_task_id"] and row.get("parent_id") == pin["parent_id"]
                and row["revision"] == 1 and digest(row["content"].encode()) ==
                (pin["parent_sha256"] if attachment else doc["sources"][key]), "source revision changed")
        if attachment:
            item, = [x for x in cards[issue]["attachments"] if x["id"] == key]
            available(item)
            require(item["workspace_id"] == spec["workspace_id"] and row["author_id"] == pin["uploader_id"]
                    and row["author_type"] == pin["uploader_type"] and row["revision"] == pin["parent_revision"]
                    and all(item[k] == pin[k] for k in ("issue_id", "comment_id", "filename", "size_bytes",
                                                        "uploader_id", "uploader_type")), "attachment moved")
            if not metadata_only:
                data = fetch(spec, uuid(key), item)
                require(len(data) == pin["size_bytes"] and digest(data) == doc["sources"][key], "attachment changed")
        else:
            require(all(row.get(k) == v for k,v in pin.items() if k not in ("kind","source_issue")),
                    "source identity changed")
        if row["author_type"] == "agent":
            # A pinned parent-card run can have delivered to the audio leaf.
            origin = uuid(pin["source_issue"])
            require(origin in (issue, spec["catalog_mandate"]["issue"]), "unrelated source run")
            if origin not in runs:
                runs[origin] = read("issue", "runs", origin)
            task, = [r for r in runs[origin] if r["id"] == uuid(row["source_task_id"])]
            require(task["status"] == "completed" and task["agent_id"] == row["author_id"]
                    and task["issue_id"] == origin, "unconfirmed source task")
    return None if metadata_only else len(checks)
