"""Install the separate, opt-in recovery entry without replacing running adapters."""
from hashlib import sha256
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from install import ROOT, PYTHON, check, deploy, put, read


def install(root, action):
    os.umask(0o077)
    directory = root/"decision-recovery-v1"
    command = root/"recover-decision"
    check(root.resolve()==root and directory.resolve()==directory and not command.is_symlink(), "unexpected link")
    script = directory/"recover_decision.py"
    wrapper = f'#!/bin/sh\nset -eu\numask 077\nexec "{PYTHON}" -I -B "{script}" "$@"\n'.encode()
    if action == "stop":
        check(read(command)==wrapper, "unexpected command")
        os.chmod(command,0o600)
        return
    deploy(root,"verify")
    check(sha256(read(root/"runtime-8af20462cd56/decision_service/project_rules.py")).hexdigest()
          == "73babd241129459cd083d8e5778f641b27154a6c25e883acd1a5778eef6e8f01",
          "verify scoped flush implementation")
    content = read(HERE/"recover_decision.py")
    compile(content,str(script),"exec")
    if action == "install":
        directory.mkdir(mode=0o700,exist_ok=True)
        check(not command.exists() or read(command)==wrapper,"different entry")
        if script.exists() and read(script)!=content:
            old = read(script)
            check(sha256(old).hexdigest()=="6b020c59252a2d8c0e8cd3817fe8565e5f613291c6893e002ddd92ebd9325725",
                  "different recovery release")
            put(directory/"recover_decision.pre-pace.py",old)
        if not script.exists() or read(script)!=content:
            put(script,content)
        if not command.exists() or not os.access(command,os.X_OK):
            put(command,wrapper,0o700)
    check(read(command)==wrapper and os.access(command,os.X_OK) and read(script)==content, "release mismatch")
    print(sha256(content).hexdigest(),command)


if __name__=="__main__":
    check(sys.argv[1:] in (["install"],["verify"],["stop"]),"choose install, verify or stop")
    install(ROOT,sys.argv[1])
