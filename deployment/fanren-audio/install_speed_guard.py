"""Patch only preverified audio writers. Default behavior checks the candidates without deploying."""
import argparse
import base64
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile
from uuid import uuid4

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import install_guard as mac

ROOT = mac.ROOT / "audio-speed-bridge"
WIN = "D:/fanren-workspace/audio-speed-bridge"
GUARD = Path.home() / ".config/authorization-guard"
NEW_SLOTS = "bd0c423b629127187d5588c9f982062ef3290f0d37f261118b0f4d862f69c78c"
SUP = "audio_speed_supervisor.py"
SLOTS = "audio_speed_slots.py"
DIGESTS = {
    "mac": {SUP:"1e347de964872a2b8a3a3998130f8e4cb3dedf9ea838e5b7b16499bc80ea16af",
            SLOTS:"1950f10306433f8843daefc6e6dd080f390fc9570c743a2e7641caa60992ecc9"},
    "win": {SUP:"439dcad34d4bc5181efd8697c1e11cc89a49ac30c83beb3d8244e010acaa7170", SLOTS:mac.BASE},
}


def digest(body):
    return sha256(body).hexdigest()


def candidates(platform, supervisor):
    mac.check(digest(supervisor) == DIGESTS[platform][SUP], "unknown host supervisor")
    anchor = b"            return original(*args)"
    mac.check(supervisor.count(anchor)==1, "changed worker entry")
    writer = supervisor.replace(anchor, b"            from audio_speed_slots import guarded_generation\n"
                                       b"            return guarded_generation(record, original, args)")
    compile(writer, SUP, "exec")
    slots = mac.read(Path(__file__).resolve().parents[3]/"fanren-work/scripts"/SLOTS)
    mac.check(digest(slots) == NEW_SLOTS, "unexpected candidate slots")
    if platform == "mac":
        slots = mac.patched(slots)
    guard = {name:mac.read(GUARD/name) for name in ("guard_writer.py", "cert.pem", "endpoint.json")}
    compile(guard["guard_writer.py"], "guard_writer.py", "exec")
    return {**guard, SLOTS:slots, SUP:writer}


def local(apply, stamp):
    files = candidates("mac", mac.read(ROOT/SUP))
    with (mac.ROOT/"production/.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        mac.check(not mac.busy(mac.ROOT), "active production operation")
        originals = {k:mac.read(ROOT/k) for k in DIGESTS["mac"]}
        mac.check({k:digest(b) for k,b in originals.items()} == DIGESTS["mac"], "changed Mac writer")
        for k in files.keys() - originals.keys():
            mac.check(not (ROOT/k).exists(), "guard file already installed")
        if apply:
            backup = ROOT / stamp
            backup.mkdir(mode=0o700)
            for k,v in originals.items():
                mac.put(backup/k,v)
            for k,v in files.items():
                mac.put(ROOT/k,v)
    return files


def windows(apply, stamp):
    config = json.loads(mac.read(ROOT/"audio-speed-bridge.json"))
    host = config["ssh_host"]
    mac.check(host == "admin@192.168.100.35", "unexpected Win host")
    flags = ["-oBatchMode=yes","-oStrictHostKeyChecking=yes","-oConnectTimeout=10","-oForwardAgent=no"]
    def run(script):
        code = "$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue';" + script
        return subprocess.check_output(["ssh","-T",*flags,host,"powershell.exe","-NonInteractive","-NoProfile",
                                        "-EncodedCommand",base64.b64encode(code.encode("utf-16le")).decode()],timeout=30)
    check = f"$p='{WIN}';" + "".join(f"if ((Get-FileHash -LiteralPath \"$p/{k}\").Hash -ne '{h}') {{throw 'drift'}};"
                                    for k,h in DIGESTS["win"].items())
    check += """if (Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {
        $_.CommandLine -match 'audio_speed_bridge|role_cast|win_role|retake_tihun|continue_episode|rerecord_cast|generate_custom_voice|cast_episode|serial'
    }) {throw 'active audio operation'};"""
    source = run(check+f"[Convert]::ToBase64String([IO.File]::ReadAllBytes(\"$p/{SUP}\"))")
    files = candidates("win", base64.b64decode(source))
    check += "".join(f"if (Test-Path -LiteralPath \"$p/{k}\") {{throw 'guard already present'}};"
                     for k in files.keys()-DIGESTS["win"].keys())
    run(check)
    if apply:
        stage = WIN + "/stage-" + stamp
        with tempfile.TemporaryDirectory() as tmp:
            for name,body in files.items():
                (Path(tmp)/name).write_bytes(body)
            subprocess.run(["scp",*flags,"-r",tmp,host+":"+stage],check=True,timeout=60)
        hashes = "".join(f"if ((Get-FileHash -LiteralPath \"$dir/{k}\").Hash -ne '{digest(v)}') {{throw 'drift'}};"
                         for k,v in files.items())
        # Keep the UTF-16 encoded SSH command below cmd.exe's command-line limit.
        names = ",".join(f"'{k}'" for k in files)
        old = ",".join(f"'{k}'" for k in DIGESTS["win"])
        run(check + "function VerifyFiles($dir) {" + hashes + "};" +
            f"$dir='{stage}';VerifyFiles $dir;" +
            f"$backup='{WIN}/{stamp}';[IO.Directory]::CreateDirectory($backup)|Out-Null;" +
            f"foreach ($k in @({old})) {{Copy-Item -LiteralPath \"$p/$k\" -Destination $backup}};" +
            f"foreach ($k in @({names})) {{Move-Item -LiteralPath \"$dir/$k\" -Destination \"$p/$k\" -Force}};" +
            "VerifyFiles $p")
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=["mac","win"])
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    stamp = "before-guard-" + uuid4().hex
    print(args.host, "backup "+stamp if args.apply else "preflight", flush=True)
    files = (local if args.host=="mac" else windows)(args.apply, stamp)
    print({k:digest(files[k]) for k in (SLOTS,SUP)})
