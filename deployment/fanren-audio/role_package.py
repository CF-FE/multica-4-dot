"""Same content-addressed audio adapter on the operator and the production host."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from uuid import UUID

HERE = Path(__file__).resolve().parent
REMOTE = "D:/fanren-workspace/audio-speed-runtime/role-readers"
FILES = ("role_window.py", "role_reader.py", "role_scopes.json", "audio_pace.py", "role_first.py", "role_cast.py", "win_role.py",
         "selection_plan.py", "win_assembly.py", "role_source.py", "managed_voice.py", "assembly_history.py", "audio_integrity.py", "audio_pace_policy.py")


def sources():
    pace = HERE/"pace/audio_pace.py"
    if not pace.exists() and HERE.name == "fanren-audio" and HERE.parent.name == "deployment":
        pace = HERE.parents[2]/"fanren-work/scripts/audio_pace.py"
    paths = {"assembly_history.py": HERE/"assembly/assembly_history.py", "audio_pace.py":pace,"audio_pace_policy.py":pace.with_name("audio_pace_policy.py"),
             "audio_integrity.py":HERE.parent/"production_cycle/audio_integrity.py"}
    guard = Path.home()/".config/authorization-guard"
    files = {name: paths.get(name, HERE/name).read_bytes() for name in FILES}
    for name in ("guard_writer.py", "cert.pem", "endpoint.json", "dispatch.cer"):
        files[name] = (guard/name).read_bytes()
    return files


def package():
    files = sources()
    digests = {name: sha256(data).hexdigest() for name, data in files.items()}
    revision = sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()
    return revision, digests


def verify_package(folder, digests):
    # Keep the encoded command below Windows' command length limit. Names are fixed release inputs.
    records = ";".join(f"'{name}'='{value}'" for name,value in digests.items())
    return (f"$p='{folder}';$h=@{{{records}}};"
            "foreach ($n in $h.Keys) {if ((Get-FileHash -LiteralPath (Join-Path $p $n)).Hash "
            "-ne $h[$n]) {throw 'reader drift'}};")


def command(config, issue, write=False, *, assembly=None):
    revision, digests = package()
    folder = REMOTE+"/"+revision
    key = str(UUID(issue))
    host = config["ssh_host"]
    py = config["win_python"]
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._@:-]*", host) or "'" in py or "\n" in py:
        raise ValueError("invalid host binding")
    lines = ["$ErrorActionPreference='Stop'", "$ProgressPreference='SilentlyContinue'"]
    lines.append(verify_package(folder,digests))
    script = "win_role.py" if write else "role_reader.py"
    if assembly is not None:
        if assembly not in ("assembly-check","assembly-plan","adopt-preview","adopt-role") or write:
            raise ValueError("invalid assembly operation")
        script = "win_assembly.py"
    suffix = " "+assembly if assembly else ""
    lines += [f"& '{py}' -IB -X utf8 '{folder}/{script}' '{key}'{suffix}", "exit $LASTEXITCODE"]
    data = base64.b64encode("\n".join(lines).encode("utf-16le")).decode()
    return ["/usr/bin/ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                             "-oConnectTimeout=10", "-oForwardAgent=no", "-oClearAllForwardings=yes", host,
                             "powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", data]


def remote(config, issue):
    result = subprocess.run(command(config, issue),
                            capture_output=True, stdin=subprocess.DEVNULL, timeout=155)
    if result.returncode:
        raise ValueError("Win readback unavailable or evidence changed; reconcile original")
    return json.loads(result.stdout)
