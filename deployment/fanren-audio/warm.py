"""Use only the daemon's active task context for this child process."""
import json
import os
from pathlib import Path
import sys
from uuid import UUID

FIELDS=("MULTICA_TASK_ID","MULTICA_TASK_CONFIG_ROOT","MULTICA_TASK_SLOT","MULTICA_TOKEN")


def overlay_env(env):
    if "MULTICA_TASK_ENV_FILE" not in env:
        return dict(env)
    path=Path(env["MULTICA_TASK_ENV_FILE"])
    if not path.is_absolute():
        raise ValueError("expected an absolute task overlay path")
    state=json.loads(path.read_bytes())
    current=state.get("env") if isinstance(state,dict) else None
    if not isinstance(current,dict) or state.get("active") is not True:
        raise ValueError("no active native Run")
    if not all(isinstance(current.get(k),str) and current[k] for k in FIELDS):
        raise ValueError("incomplete native Run")
    task=current["MULTICA_TASK_ID"]
    if (str(UUID(task))!=task or not current["MULTICA_TOKEN"].startswith("mat_")
            or not Path(current["MULTICA_TASK_CONFIG_ROOT"]).is_absolute()
            or env.get("MULTICA_TASK_ID") not in (None,"",task)):
        raise ValueError("stale native Run")
    return {**env,**{k:current[k] for k in FIELDS}}


if __name__=="__main__":
    root=Path(__file__).resolve().parent.parent
    try:
        env=overlay_env(os.environ)
    except (ValueError, OSError, TypeError):
        sys.exit("audio-cycle: inactive, unavailable or inconsistent native Run context")
    if sys.argv[1]=="cycle":
        command=[sys.executable,"-I","-B",str(root/"cycle/audio_cycle.py")]
    elif sys.argv[1]=="registrar":
        command=[str(root/"run")]
        env["FANREN_RESOLVED_RUN"]="1"
    else:
        sys.exit("unknown audio entry")
    os.execve(command[0],command+sys.argv[2:],env)
