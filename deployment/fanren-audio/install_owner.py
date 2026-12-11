"""Install the original Run post-hook last. Rollback never alters ledgers or in-flight grants."""
import argparse
import os
import sys
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

ROOT = Path("/Users/ghy/.config/decision-service/fanren-cover")
HERE = Path(__file__).resolve().parent
BASE = "7b001622ec90b40144133c3161e4e79de47c2fe5a1b11a6dfaf29f8db6f1eec0"
ANCHOR = b"unset DECISION_OUTCOME_REPORT_ATTESTATION_KEY\n"


def put(path, body, mode):
    if path.is_symlink():
        raise ValueError("unexpected link")
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as out:
            out.write(body)
            os.fchmod(fd,mode)
            out.flush()
            os.fsync(fd)
        os.replace(name,path)
    finally:
        Path(name).unlink(missing_ok=True)


def deploy(root, mode, base=BASE):
    sys.path.insert(0, str(HERE.parent))
    from production_cycle.install import bootstrap, legacy_guard
    if legacy_guard(root, mode):
        return
    run, saved = root/"run", root/"run.before-clou164"
    if any(p.is_symlink() for p in [run,saved,root/"cycle",root/"audio-cycle"]) or root.resolve()!=root:
        raise ValueError("non-physical target")
    before = saved.read_bytes() if saved.exists() else run.read_bytes()
    if sha256(before).hexdigest()!=base or before.count(ANCHOR)!=1:
        raise ValueError("original launcher differs")
    target = before.replace(ANCHOR, ANCHOR+(HERE/"owner-hook.sh").read_bytes())
    subprocess.run(["/bin/sh","-n"],input=target,check=True)
    current = run.read_bytes()
    initial = sha256(current).hexdigest() == "7e44b0e26663b7d2ae68155aef0cf612ee9db98a434e3fa85c13301f0b8a07aa"
    # The audited cover overlay preserves this hook. Never let an audio-only
    # install or rollback remove the other scene from the shared launcher.
    if mode=="verify" and sha256(current).hexdigest()=="33d01a3fe7a4d667660b3d0a8726a37c07cc5d391e3962db3363f97895fd6dce":
        if (root/"cover/original-run").read_bytes()!=target:
            raise ValueError("cover release did not retain the reviewed audio launcher")
        target=current
    if current not in (before,target) and not initial:
        raise ValueError("launcher drift")
    if mode == "rollback":
        if current!=before:
            put(run,before,0o700)
        return
    payload = {root/"audio-cycle":(HERE/"audio-cycle").read_bytes()}
    for name in ("audio_cycle.py","settings.json","warm.py"):
        payload[root/"cycle"/name]=(HERE/name).read_bytes()
    for p,body in payload.items():
        prior_wrapper = (p.name=="audio-cycle" and initial and p.is_file() and
            sha256(p.read_bytes()).hexdigest()=="6cf4bcd703a0015d63b405a59234cfca4d4928b9757f0c1f0f563216ee304b69")
        prior_cycle = (p.name=="audio_cycle.py" and p.is_file() and
            sha256(p.read_bytes()).hexdigest() in {
            "29d18c3934d805b6c47861a97baef0c8e9dbc6c6ee064827ebd25788f3403b0b",
            "e167ebe24c106592fa4e8a5b14497f98e5bc92cebb077ec03eb2b056735eb235",
            "27bb7d4371a517b4f20b04e9e6ea1f110154714972dba573235287d5d30f337f"})
        if p.is_symlink() or (p.exists() and p.read_bytes()!=body and not prior_wrapper and not prior_cycle):
            raise ValueError(f"unreviewed file or upgrade at {p}")
    if mode=="install":
        bootstrap(root)
        (root/"cycle").mkdir(mode=0o700,exist_ok=True)
        if not saved.exists():
            put(saved,before,0o600)
        for p,body in reversed(payload.items()):
            if not p.exists() or p.read_bytes()!=body:
                if p.name=="audio_cycle.py" and p.exists():
                    rollback=p.with_name("audio_cycle.py.before-"+sha256(p.read_bytes()).hexdigest()[:12])
                    if rollback.is_symlink() or (rollback.exists() and rollback.read_bytes()!=p.read_bytes()):
                        raise ValueError("different cycle recovery file")
                    if not rollback.exists():
                        put(rollback,p.read_bytes(),0o600)
                put(p,body,0o700 if p.name=="audio-cycle" else 0o600)
        if run.read_bytes()!=current:
            raise ValueError("concurrent launcher replacement")
        if current!=target:
            put(run,target,0o700)
    for p,body in {**payload,run:target}.items():
        if p.read_bytes()!=body:
            raise ValueError(f"installed bytes differ at {p}")
        print(p.name,sha256(body).hexdigest())


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("mode",choices=["install","verify","rollback"])
    action=parser.parse_args().mode
    if action!="verify":
        processes=subprocess.check_output(["/bin/ps","-axo","args="],text=True)
        if any(str(ROOT)+"/" in line and any(k in line for k in ("cover_decision.py","audio_cycle.py","audio_speed_bridge.py mac run"))
               for line in processes.splitlines()):
            raise SystemExit("active production operation; defer release")
    deploy(ROOT,action)
