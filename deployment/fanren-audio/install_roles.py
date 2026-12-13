"""Publish additive, read-only Win support. Mac release selects it by content digest."""
import base64
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
from role_package import package, sources, REMOTE, remote


def stage(config):
    host = config["ssh_host"]
    flags = ["-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=10", "-oForwardAgent=no"]
    def run(script):
        data = base64.b64encode(("$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';"
                                + script).encode("utf-16le")).decode()
        value = subprocess.run(["/usr/bin/ssh", "-T", *flags, host, "powershell.exe", "-NoProfile",
                                "-NonInteractive", "-EncodedCommand", data], capture_output=True, timeout=45)
        if value.returncode:
            raise RuntimeError("Win staging failed; read original version before recovery")
        return value.stdout.strip()

    rev, checks = package()
    live, tmp = REMOTE+"/"+rev, REMOTE+"/stage-"+uuid4().hex
    state = run(f"[IO.Directory]::CreateDirectory('{REMOTE}') | Out-Null;Test-Path '{live}'")
    if state == b"False":
        with tempfile.TemporaryDirectory() as scratch:
            for name, content in sources().items():
                (Path(scratch)/name).write_bytes(content)
            subprocess.run(["/usr/bin/scp", *flags, "-r", scratch, f"{host}:{tmp}"], timeout=90, check=True)
        script = "".join(f"if ((Get-FileHash '{tmp}/{n}').Hash -ne '{d}') {{throw 'digest'}};"
                         for n, d in checks.items())
        run(script+f"[IO.Directory]::Move('{tmp}','{live}')")
    return rev


if __name__ == "__main__":
    config = json.loads((Path.home()/".config/decision-service/fanren-cover/audio-speed-bridge/audio-speed-bridge.json").read_bytes())
    if sys.argv[1:] == ["stage"]:
        print(stage(config))
    elif sys.argv[1:] == ["verify"]:
        for issue in json.loads(sources()["role_scopes.json"])["episodes"]:
            result = remote(config, issue)
            print(issue, result["receipt_sha256"], result["model_loaded"], result["wav_written"])
    else:
        raise SystemExit("stage or verify")
