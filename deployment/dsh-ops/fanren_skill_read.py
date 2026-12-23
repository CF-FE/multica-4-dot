"""Win DSH stdio MCP. Read one pinned GitHub Skill into the current Run only."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile


REV = "d26d2a04f85e4b9d7e5139a79b6e54dd9e478261"
REMOTE = "git@github.com:CF-FE/fanren-work.git"
PINS = {
    "fanren-script": "9c28f2a21ce64c72755191013b2b8c4080156410eb499bde9648cd343e493fe4",
    "fanren-assembly": "6597ac0a466fc1e665c5ee7ba8929eb670a5b8a919468ec5c1005b6fe619fcae",
    "fanren-subtitle": "3cc7a8c43a41f8b4c0ee1ff9d5e013c732aa152a5817c8c3367e862f451efe9c",
    "fanren-visual": "a15edf1c28141cab5d5cad8dc15bba013bf7654200aa7f1a86af82697d3ab685",
    "fanren-audio": "63bd684a464870b9a8ed7a67ea087464f235e1a38c9a5b1f7cdb6c712344dcdd",
}
AGENTS = {"956acca2-b8a6-4c52-92fa-3718de77abb7", "189a1c3e-0601-4926-94a9-43ddb51cbc15",
          "ebe008e0-c3bf-455a-856c-453dcd34d0bd", "57fee1c5-429c-4f28-86a6-1194def8b3bd"}
TOOL = {"name": "read_fanren_skill",
        "description": f"Read CF-FE/fanren-work GitHub Skill at {REV} via SSH. "
                       "Read the local copy in directory. Use python_executable with -B for its scripts. "
                       "Returns SHA256 per file. No script execution or repository writes.",
        "inputSchema": {"type": "object", "properties": {"skill": {"type": "string", "enum": list(PINS)}},
                        "required": ["skill"], "additionalProperties": False}}
CACHE = Path(__file__).resolve().parent / REV


def verified(root, name):
    if root.resolve() != root or not root.is_dir():
        raise ValueError("missing or redirected package")
    data = {}
    for path in root.rglob("*"):
        if path.resolve() != path:
            raise ValueError("redirected package entry")
        if path.is_file():
            data[path.relative_to(root).as_posix()] = path.read_bytes()
    digest = hashlib.sha256()
    for key in sorted(data):
        digest.update(key.encode() + b"\0" + hashlib.sha256(data[key]).digest())
    if digest.hexdigest() != PINS[name]:
        raise ValueError("package differs from pinned tree")
    return data


def prepare():
    """Host-side provisioning only. Never pass the SSH identity to a Run."""
    if CACHE.exists():
        for name in PINS:
            verified(CACHE / name, name)
        return
    git = r"C:\Program Files\Git\cmd\git.exe"
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "USERPROFILE", "TEMP", "TMP", "WINDIR",
           "COMSPEC", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "SYSTEMDRIVE", "USERNAME",
           "HOMEDRIVE", "HOMEPATH") if k in os.environ}
    env.update(PATH=r"C:\Windows\System32;C:\Windows\System32\OpenSSH;C:\Program Files\Git\cmd",
               HOME=env["USERPROFILE"], GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="NUL",
               GIT_TERMINAL_PROMPT="0", GIT_SSH_VARIANT="ssh",
               GIT_SSH_COMMAND="C:/Windows/System32/OpenSSH/ssh.exe -F NUL -o BatchMode=yes "
                               "-o StrictHostKeyChecking=yes -o ForwardAgent=no -o ConnectTimeout=8")
    with tempfile.TemporaryDirectory(dir=CACHE.parent) as tmp:
        def run(*args):
            subprocess.run([git, "-c", "core.autocrlf=false", *args], cwd=tmp, check=True,
                           timeout=22, stdin=subprocess.DEVNULL, capture_output=True, env=env)
        run("init", "-q")
        run("remote", "add", "origin", REMOTE)
        run("fetch", "--no-tags", "--depth=1", "--filter=blob:none", "origin", REV)
        run("sparse-checkout", "set", "--no-cone", *("/skills/"+k+"/" for k in PINS))
        run("checkout", "--detach", REV)
        source = Path(tmp) / "skills"
        for name in PINS:
            verified(source / name, name)
        # A rename from a private Windows tempfile retains its restricted ACL.
        # Copy only verified bytes to a new directory inheriting the integration ACL.
        stage = CACHE.parent / ("prepare-" + secrets.token_hex(8))
        stage.mkdir()
        for name in PINS:
            materialize(stage / name, verified(source / name, name))
        stage.rename(CACHE)


def worktree():
    cwd = Path.cwd().resolve()
    roots = (Path.home() / "multica_workspaces", Path.home() / "AppData/Local/MulticaReview/runs")
    if (cwd.parents[2] not in roots or cwd.parent.parent.name != "cloud-work-bb5c5700b1af"
            or not re.fullmatch(r"clou-\d+-[a-f0-9]{12}", cwd.parent.name) or cwd.name != "worktree"):
        raise ValueError("expected a cloud-work isolated Run worktree")
    agent = os.getenv("MULTICA_AGENT_ID")
    task = os.getenv("MULTICA_TASK_ID")
    if agent and agent not in AGENTS:
        raise ValueError("unassigned agent")
    if task and not cwd.parent.name.endswith("-"+task[-12:]):
        raise ValueError("Run directory mismatch")
    return cwd


def materialize(target, data):
    # Use ordinary inherited permissions, not tempfile's Windows 0700 ACL.
    target.mkdir()
    for key, value in data.items():
        path = target / key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(value)


def read_skill(name):
    if name not in PINS:
        raise ValueError("unknown skill")
    cwd = worktree()
    data = verified(CACHE / name, name)
    # The runtime can checkpoint a Run's worktree and check it out again with
    # different line endings. Keep these exact bytes out of those checkpoints.
    scratch = cwd / ("fanren-input-" + cwd.parent.name[-12:])
    if not scratch.exists():
        scratch.mkdir()
        with (scratch / ".gitignore").open("xb") as stream:
            stream.write(b"*\n")
    ignore = scratch / ".gitignore"
    if ignore.resolve() != ignore or ignore.read_bytes() != b"*\n":
        raise ValueError("unexpected Run scratch directory")
    target = scratch / (name+"-"+REV[:12])
    if not target.exists():
        materialize(target, data)
    copy = verified(target, name)
    return dict(repository="CF-FE/fanren-work", commit=REV, skill=name, directory=target.relative_to(cwd).as_posix(),
                python_executable=str(CACHE.parent / "venv/Scripts/python.exe"),
                sha256={k:hashlib.sha256(v).hexdigest() for k,v in copy.items()})


def answer(message):
    method = message["method"]
    params = message.get("params", {})
    if method == "initialize":
        supported = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
        version = params.get("protocolVersion")
        return dict(protocolVersion=version if version in supported else supported[-1],
                    capabilities={"tools":{}}, serverInfo={"name":"fanren-repo","version":"1.0.0"})
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools":[TOOL]}
    if method != "tools/call":
        raise LookupError(method)
    try:
        args = params["arguments"]
        if params["name"] != TOOL["name"] or set(args) != {"skill"}:
            raise ValueError("expected read_fanren_skill(skill)")
        result = read_skill(args["skill"])
        return {"content":[{"type":"text","text":json.dumps(result)}]}
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
        return {"isError":True,"content":[{"type":"text","text":str(exc)}]}


if __name__ == "__main__":
    if sys.argv[1:] == ["--prepare"]:
        prepare()
        print(REV)
        sys.exit(0)
    for line in sys.stdin.buffer:
        reply = {"jsonrpc":"2.0", "id":None}
        try:
            request = json.loads(line)
            if "id" not in request:
                continue
            reply["id"] = request["id"]
            reply["result"] = answer(request)
        except LookupError:
            reply["error"] = {"code":-32601,"message":"Unknown method"}
        except (TypeError, ValueError, AttributeError):
            reply["error"] = {"code":-32600,"message":"Invalid request"}
        print(json.dumps(reply), flush=True)
