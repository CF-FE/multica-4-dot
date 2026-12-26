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


REV = "fe2da1de9a5ab4b22db0bfa9ddd0cedd8d154eea"
AUDIO_REV = "7d5f6673d634e8d82daa81ae99241e018f2d3805"
AUDIO_PIN = "15355c9bbbea04d6ec6157cb53ab99f35c278f5ebc0fed97f3203a83f393e9eb"
AUDIO_AGENT = "956acca2-b8a6-4c52-92fa-3718de77abb7"
REMOTE = "git@github.com:CF-FE/fanren-work.git"
PINS = {
    "fanren-script": "c238b65c1628e8287f0b1fbd7a2f1af35c215414da27d9bac1ebdcf5c62f28c7",
    "fanren-assembly": "822c825ee9192a072b279a469e0e9879fe0771a72d57418c0a868f7581d0fcb1",
    "fanren-subtitle": "ac8818326952aea43e97c4fad6ea8e0425cc7b8dca4ca6466971220a2385ce67",
    "fanren-visual": "e993e3083aa3e276b31265e4c024a170c25f97bcf9d213a3a5ece84ff7fb4a11",
    "fanren-audio": "9c41410f25db9bc52d4a5ff1d937a7d4ed99542aeb82ac2cbb71592ba1b2261e",
}
AGENTS = {AUDIO_AGENT, "189a1c3e-0601-4926-94a9-43ddb51cbc15",
          "ebe008e0-c3bf-455a-856c-453dcd34d0bd", "57fee1c5-429c-4f28-86a6-1194def8b3bd"}
TOOL = {"name": "read_fanren_skill",
        "description": "Read the role-pinned CF-FE/fanren-work Skill. Check the returned commit. "
                       "Read the local copy in directory. Use python_executable with -B for its scripts. "
                       "Returns SHA256 per file. No script execution or repository writes.",
        "inputSchema": {"type": "object", "properties": {"skill": {"type": "string", "enum": list(PINS)}},
                        "required": ["skill"], "additionalProperties": False}}
CACHE = Path(__file__).resolve().parent / REV


def verified(root, name, pins=PINS):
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
    if digest.hexdigest() != pins[name]:
        raise ValueError("package differs from pinned tree")
    return data


def prepare():
    """Host-side provisioning only. Never pass the SSH identity to a Run."""
    _prepare(REV, PINS, CACHE)
    _prepare(AUDIO_REV, {"fanren-audio": AUDIO_PIN}, CACHE.parent / AUDIO_REV)


def _prepare(rev, pins, cache):
    if cache.exists():
        for name in pins:
            verified(cache / name, name, pins)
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
    with tempfile.TemporaryDirectory(dir=cache.parent) as tmp:
        def run(*args):
            subprocess.run([git, "-c", "core.autocrlf=false", *args], cwd=tmp, check=True,
                           timeout=22, stdin=subprocess.DEVNULL, capture_output=True, env=env)
        run("init", "-q")
        run("remote", "add", "origin", REMOTE)
        run("fetch", "--no-tags", "--depth=1", "--filter=blob:none", "origin", rev)
        run("sparse-checkout", "set", "--no-cone", *("/skills/"+k+"/" for k in pins))
        run("checkout", "--detach", rev)
        source = Path(tmp) / "skills"
        for name in pins:
            verified(source / name, name, pins)
        # A rename from a private Windows tempfile retains its restricted ACL.
        # Copy only verified bytes to a new directory inheriting the integration ACL.
        stage = cache.parent / ("prepare-" + secrets.token_hex(8))
        stage.mkdir()
        for name in pins:
            materialize(stage / name, verified(source / name, name, pins))
        stage.rename(cache)


def resumed_leader(cwd, agent, task):
    # v0.17.1 keeps the original .task_owner when resuming the leader session.
    # Check the daemon's two independent bindings, never a caller-supplied path.
    if (cwd.name != "workdir" or agent != "ebe008e0-c3bf-455a-856c-453dcd34d0bd"
            or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", task)):
        return False
    ws = "e25be43b-82b6-419d-9085-bb5c5700b1af"
    if os.getenv("MULTICA_WORKSPACE_ID") != ws:
        return False

    def marker(path):
        if path.resolve() != path or not path.is_file():
            raise ValueError("missing or redirected daemon marker")
        obj = json.loads(path.read_bytes())
        if not isinstance(obj, dict):
            raise ValueError("invalid daemon marker")
        return obj

    owner = marker(cwd.parent / ".task_owner")
    env = marker(cwd.parent / ".managed_env.json")
    ctx = marker(cwd / ".multica/daemon_task_context.json")
    return (owner.get("workspace_id") == env.get("workspace_id") == ws
            and str(owner.get("task_id", ""))[-12:] == cwd.parent.name[-12:]
            and env.get("managed_by") == "multica-daemon-managed-env"
            and ctx.get("managed_by") == "multica-daemon-task"
            and env.get("agent_id") == ctx.get("agent_id") == agent
            and bool(env.get("issue_id")) and env["issue_id"] == ctx.get("issue_id"))


def run_directory():
    cwd = Path.cwd().resolve()
    roots = (Path.home() / "multica_workspaces", Path.home() / "AppData/Local/MulticaReview/runs")
    # Native squad review runs use workdir (no repository checkout).
    root = cwd.parent.parent.parent
    if (root not in roots or cwd.parent.parent.name != "cloud-work-bb5c5700b1af"
            or not re.fullmatch(r"clou-\d+-[a-f0-9]{12}", cwd.parent.name)
            or not (cwd.name == "worktree" or (root == roots[0] and cwd.name == "workdir"))):
        raise ValueError("expected an isolated cloud-work Run directory")
    agent = os.getenv("MULTICA_AGENT_ID")
    task = os.getenv("MULTICA_TASK_ID")
    if agent and agent not in AGENTS:
        raise ValueError("unassigned agent")
    if task and not cwd.parent.name.endswith("-"+task[-12:]) and not resumed_leader(cwd, agent, task):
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
    cwd = run_directory()
    rev, cache, pins = REV, CACHE, PINS
    if name == "fanren-audio" and os.getenv("MULTICA_AGENT_ID") == AUDIO_AGENT:
        rev, cache, pins = AUDIO_REV, CACHE.parent / AUDIO_REV, {name: AUDIO_PIN}
    data = verified(cache / name, name, pins)
    # The runtime can checkpoint a Run's worktree and check it out again with
    # different line endings. Keep these exact bytes out of those checkpoints.
    scratch = cwd / "fanren-skills"
    if not scratch.exists():
        scratch.mkdir()
        with (scratch / ".gitignore").open("xb") as stream:
            stream.write(b"*\n")
    ignore = scratch / ".gitignore"
    if ignore.resolve() != ignore or ignore.read_bytes() != b"*\n":
        raise ValueError("unexpected Run scratch directory")
    target = scratch / (name+"-"+rev[:12])
    if not target.exists():
        materialize(target, data)
    copy = verified(target, name, pins)
    return dict(repository="CF-FE/fanren-work", commit=rev, skill=name, directory=target.relative_to(cwd).as_posix(),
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
        print(REV, AUDIO_REV)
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
