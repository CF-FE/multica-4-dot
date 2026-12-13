"""Same content-addressed read-only reader on the operator and the production host."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from uuid import UUID

HERE = Path(__file__).resolve().parent
REMOTE = "D:/fanren-workspace/audio-speed-runtime/role-readers"
FILES = ("role_reader.py", "role_scopes.json", "audio_pace.py")


def sources():
    pace = HERE/"pace/audio_pace.py"
    if not pace.exists() and HERE.name == "fanren-audio" and HERE.parent.name == "deployment":
        pace = HERE.parents[2]/"fanren-work/scripts/audio_pace.py"
    return {name: (pace if name == "audio_pace.py" else HERE/name).read_bytes() for name in FILES}


def package():
    files = sources()
    digests = {name: sha256(data).hexdigest() for name, data in files.items()}
    revision = sha256(json.dumps(digests, sort_keys=True).encode()).hexdigest()
    return revision, digests


def remote(config, issue):
    revision, digests = package()
    folder = REMOTE+"/"+revision
    key = str(UUID(issue))
    host = config["ssh_host"]
    py = config["win_python"]
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._@:-]*", host) or "'" in py or "\n" in py:
        raise ValueError("invalid host binding")
    lines = ["$ErrorActionPreference='Stop'", "$ProgressPreference='SilentlyContinue'"]
    for name, digest in digests.items():
        lines.append(f"if ((Get-FileHash -LiteralPath '{folder}/{name}').Hash -ne '{digest}')"
                     " {throw 'reader drift'}")
    lines += [f"& '{py}' -IB -X utf8 '{folder}/role_reader.py' '{key}'", "exit $LASTEXITCODE"]
    data = base64.b64encode("\n".join(lines).encode("utf-16le")).decode()
    result = subprocess.run(["/usr/bin/ssh", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                             "-oConnectTimeout=10", "-oForwardAgent=no", "-oClearAllForwardings=yes", host,
                             "powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", data],
                            capture_output=True, stdin=subprocess.DEVNULL, timeout=155)
    if result.returncode:
        raise ValueError("Win readback unavailable or evidence changed; reconcile original")
    return json.loads(result.stdout)
