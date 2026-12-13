"""Owner relay for the signed-off internal selection. No synthesis or quota commands."""
import argparse
import base64
import json
import re
import subprocess
import sys
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ISSUE = "01a22d2f-87b0-7b0e-a023-b9154df34c60"
PROJECT = "be3d81b3-9bbd-4b58-98f6-6180911cea96"
CHOICE = "01a26d44-040b-737f-a3d1-981df7b43090"
HANDOFF = "01a26d44-91cf-79b5-9c01-ac285d540e7a"
OWNER_NOTE = "01a26d48-62bb-71e3-98ea-0478eb8d2a7b"
OWNER_RUN = "01a26d44-91ec-75a4-9296-904f188f2729"
PACKAGE = "ff5a3826bbefaba9dd7547245ea1c4974905bf282d4ad8766bbde9f97d983802"
INDEX = "135c1a96cfc03a3fbc322fb2e16d2903b3c72cc75bcfb51ccb49f06ff42454f5"
BINDING = "bbe623f9120a15703f9c89c54bdacddd14cbb9f987bcb039d5f259e017fdf2e3"
FILES = [(CHOICE, "01a26d44-03ca-722e-a702-70850be13f18", "CLOU-122-v1-five.zip", PACKAGE),
         (OWNER_NOTE, "01a26d48-6214-7b27-bee6-3ac38a4596fc", "index.json", INDEX)]


def pinned(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise RuntimeError(f"dependency drift: {path.name}")
    mod = module_from_spec(spec_from_file_location(path.stem, path))
    exec(compile(raw, str(path), "exec"), vars(mod))
    return mod


base = pinned(HERE / "rerecord_authority.py", "45901b3b7899c106d1848cf9b2056e67c1b7f2f54c369ee13e206f6d311e7ec7")
require = base.require
base.ISSUE = ISSUE
base.REQUEST, base.RESPONSE = b"SELECTED_V1_REQUEST ", b"SELECTED_V1_RESPONSE "
base.RESPONSE_SECONDS = 125
original_authorize = base.authorize
TRANSFER = "66f4decc-93e8-51a3-9e2f-f5699d6a8033"
PROOFS = {
    CHOICE: ("member", "e4bbeb4b-52ec-44bd-94c1-0795c376ed05", None, None,
             "115acb745e0fb6f64014718320c760d01f4dc8e49c4c11493e2c7781e874c239"),
    HANDOFF: ("member", "eca63181-1450-4c18-8e4f-038d0012b973", CHOICE, None,
              "fd0d5becb37ee3e13080b50498f141064324c36f931651983658922c77365db7"),
    OWNER_NOTE: ("agent", base.OWNER, HANDOFF, OWNER_RUN,
                 "e8a01bcd16b8bfd01954403c5f14700c4711af382d88a767517edc5873b650d4")
}


def marker(run):
    require(base.uuid(run), "invalid owner Run")
    return f"CLOU122-INTERNAL-ADOPT v1 {CHOICE} {OWNER_NOTE} {PACKAGE} {BINDING} {run}"


def expected(comment, run, line):
    require(base.uuid(comment) and line == marker(run), "scope or Run mismatch")
    return dict(issue_id=ISSUE, comment_id=comment, run_id=run, marker=line)


def authorize(note, active, comment, run, line):
    expected(comment, run, line)
    require(note["content"] == line and note["revision"] == 1 and base.uuid(note["parent_id"]) and note["transfer"] == TRANSFER,
            "need unedited owner marker under release handoff")
    return dict(original_authorize(note, active, comment, run, line), parent_id=note["parent_id"], transfer=TRANSFER)


base.authorize, base.expected_request = authorize, expected


def read_owner(comment, run, line):
    cli, current, agent = base.task_identity()
    require((current, agent) == (run, base.OWNER), "only current owner Run")
    issue = json.loads(subprocess.check_output([cli, "issue", "get", ISSUE, "--output", "json"], timeout=20))
    require((issue["project_id"], issue["id"], issue["assignee_id"]) == (PROJECT, ISSUE, base.OWNER),
            "project or owner changed")
    notes = {n["id"]: n for n in base.cli_read(cli, "issue", "comment", "list", ISSUE,
                                              "--thread", CHOICE, "--full")}
    for key, pin in PROOFS.items():
        n = notes[key]
        require(n["issue_id"] == ISSUE and not n.get("deleted_at") and n["revision"] == 1
                and n["created_at"] == n["updated_at"] and
                (n["author_type"], n["author_id"], n["parent_id"], n.get("source_task_id"),
                 sha256(n["content"].encode()).hexdigest()) == pin, f"source proof changed: {key}")
    parent = notes[notes[comment]["parent_id"]]
    require(parent["issue_id"] == ISSUE and parent["parent_id"] == OWNER_NOTE
            and parent["author_id"] == PROOFS[HANDOFF][1] and parent["author_type"] == "member"
            and parent["revision"] == 1 and not parent.get("deleted_at")
            and f"`audit-handoff:{TRANSFER}:" in parent["content"], "wrong handoff parent")
    for key, attachment, name, digest in FILES:
        item, = [x for x in notes[key]["attachments"] if x["id"] == attachment]
        require(item["filename"] == name, "unexpected attachment")
        with TemporaryDirectory(dir=Path.cwd()) as temp:
            subprocess.run([cli, "attachment", "download", attachment, "-o", temp],
                           check=True, capture_output=True, timeout=35)
            raw = (Path(temp) / name).read_bytes()
            require(len(raw) == item["size_bytes"] and sha256(raw).hexdigest() == digest, "attachment drift")
    active, = [r for r in base.cli_read(cli, "issue", "runs", ISSUE, "--active") if r["agent_id"] == base.OWNER]
    return (dict({k: notes[comment].get(k) for k in (*base.NOTE_FIELDS, "parent_id")}, transfer=TRANSFER),
            {k: active[k] for k in base.RUN_FIELDS})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("host")
    parser.add_argument("mode", choices=["marker", "preview", "adopt", "assembly-plan", "assembly-check"])
    parser.add_argument("comment", nargs="?")
    args = parser.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._@:-]*", args.host), "invalid SSH host")
    cmd = ["/usr/bin/ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=15",
           "-oForwardAgent=no", "-oClearAllForwardings=yes", args.host]
    words = args.mode
    if args.mode in ("marker", "adopt"):
        _, run, agent = base.task_identity()
        require(agent == base.OWNER, "active owner required")
        if args.mode == "marker":
            print(marker(run))
            return 0
        request = expected(args.comment, run, marker(run))
        words += f" {args.comment} {run}"
    digest = sha256((HERE / "assembly.py").read_bytes()).hexdigest()
    script = rf"""
$ErrorActionPreference = 'Stop'
$entry='D:\fanren-workspace\clou122-1107\tools\assembly-v2\assembly.py'
if ((Get-FileHash -LiteralPath $entry).Hash -ne '{digest}') {{ throw 'assembly release drift' }}
& 'D:\fanren-work\_preparation\qwen-quant-1p7b-20261030-1\venv\Scripts\python.exe' -I -B -X utf8 $entry {words}
exit $LASTEXITCODE
"""
    cmd.extend(["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand",
                base64.b64encode(script.encode("utf-16le")).decode()])
    if args.mode == "adopt":
        return base.relay(cmd, request, reader=read_owner)
    return subprocess.run(cmd, env=base.ssh_env(), stdin=subprocess.DEVNULL).returncode


if __name__ == "__main__":
    sys.exit(main())
