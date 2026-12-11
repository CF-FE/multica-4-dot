"""Install the additive repair entry. Keep original launchers, sources and ledgers."""
import json
import os
from pathlib import Path
import sqlite3
import sys
from hashlib import sha256

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from production_cycle.install import ROOT, PYTHON, check, read, put

OLD="5381ff363ee958858a248860a637d8f4ea0b69585f772ac1e7264915a652f9fb"
NEW="73babd241129459cd083d8e5778f641b27154a6c25e883acd1a5778eef6e8f01"
RULES="runtime-8af20462cd56/decision_service/project_rules.py"


def deploy(root,action):
    os.umask(0o077)
    check(root.resolve()==root,"linked root")
    shared = root/RULES
    deploy_dir=root/"cover-evidence-v1"
    backup=deploy_dir/"project_rules.before"
    command=root/"cover-evidence"
    check(deploy_dir.resolve()==deploy_dir and command.resolve()==command,"unexpected symlink")
    source=HERE.parents[2]/"decision-service/src/decision_service/project_rules.py"
    new=read(source)
    check(sha256(new).hexdigest()==NEW,"different rule engine")
    old=read(shared)
    check(sha256(old).hexdigest() in (OLD,NEW),"unknown installation")
    for name,digest in (
        ("cover/cover_cycle.py","6850b5bf84eabad3be45fa649603783200af2a142de59b5773cb86bf1a7540af"),
        ("cover/cycle.py","57da25cafbdfc74217920e19c682b2c940111876375a307a94cd3a6675ed0ee3"),
        ("cover/assets.py","d674268cab49a6269d339759961132d92025cb8bea41997cbfaa263973069c4d"),
        ("cycle/warm.py","067f387f9879ff7ce7678a97e4368026f4bb125a3483ee70542bdf22c38cc850"),
        ("releases/audio-independent-fa0a158/scripts/cover_outcome.py","ad27ccfd6a1bf91e8686c72c47694a673791c2628218049af6a51671e781e36b"),
    ):
        check(sha256(read(root/name)).hexdigest()==digest,"dependency changed: "+name)
    files={deploy_dir/n:read(HERE/n) for n in ("cover_evidence.py","supplement_evidence.py")}
    for p,b in files.items():
        compile(b,str(p),"exec")
    launcher=f'#!/bin/sh\nset -eu\numask 077\nexec "{PYTHON}" -I -B "{deploy_dir}/cover_evidence.py" "$@"\n'.encode()
    check(not command.exists() or read(command)==launcher,"unknown launcher")
    if action=="install":
        deploy_dir.mkdir(mode=0o700,exist_ok=True)
        if not backup.exists():
            check(sha256(old).hexdigest()==OLD,"no original backup")
            put(backup,old)
        check(sha256(read(backup)).hexdigest()==OLD,"backup mismatch")
        for p,b in files.items():
            if (p.name=="cover_evidence.py" and p.exists() and
                    sha256(read(p)).hexdigest()=="bc61601f48bfb278c64727cd4f88fb937edaaafe3329d154b7a54979d1493af6"):
                prior=p.with_suffix(".before-writer-read")
                check(not prior.exists() or read(prior)==read(p), "different backup")
                put(prior,read(p))
                put(p,b)
            check(not p.exists() or read(p)==b,"conflicting candidate")
            if not p.exists():
                put(p,b)
        check(read(shared)==old,"concurrent install")
        if old!=new:
            put(shared,new,shared.stat().st_mode & 0o777)
        if not command.exists():
            put(command,launcher,0o700)
        elif not os.access(command,os.X_OK):
            os.chmod(command,0o700)
    if action=="stop":
        check(read(command)==launcher,"unexpected launcher")
        os.chmod(command,0o600)
        return
    if action=="rollback":
        check(not os.access(command,os.X_OK),"stop and drain before rollback")
        with sqlite3.connect((root/"source.sqlite3").as_uri()+"?mode=ro",uri=True) as db:
            check(not db.execute("SELECT 1 FROM sites WHERE json_extract(state,'$.cover_evidence') IS NOT NULL").fetchone(),
                  "retain compatible evidence reader after first accepted amendment")
        check(sha256(read(backup)).hexdigest()==OLD,"backup mismatch")
        put(shared,read(backup),shared.stat().st_mode & 0o777)
        return
    check(read(command)==launcher and os.access(command,os.X_OK) and read(shared)==new,
          "inactive evidence entry")
    for p,b in files.items():
        check(read(p)==b,"installed file differs")
    print(json.dumps({p.name:sha256(read(p)).hexdigest() for p in (*files,shared,command)}))


if __name__=="__main__":
    check(sys.argv[1:] in (["install"],["verify"],["stop"],["rollback"]),"invalid operation")
    deploy(ROOT,sys.argv[1])
