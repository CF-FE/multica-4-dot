"""Native, no-media workstation check before a first-take assignment. No business writes."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

PROBE = "2d1ef14aa1d92cfd210e4457347a987731fd8202e74c58353f9edab8380d73d5"


def assigned(spec,task,read):
    from first_episode import require
    card=read("issue","get",spec["issue_id"])
    project=read("project","get",spec["project_id"])
    runs=read("issue","runs",spec["issue_id"],"--active")
    run,=runs
    require(card["id"]==spec["issue_id"] and card["project_id"]==project["id"]==spec["project_id"]
            and card["workspace_id"]==project["workspace_id"]==spec["workspace_id"]
            and not card.get("archived_at") and not project.get("archived_at")
            and project["lead_type"]=="agent" and project["lead_id"]==spec["lead"]
            and card["assignee_type"]=="agent" and card["assignee_id"]==spec["writer"]
            and card["status"] in ("backlog","in_progress") and run["status"]=="running"
            and run["agent_id"]==spec["writer"] and run["runtime_id"]==spec["writer_runtime"]
            and run["id"]==task and run["workspace_id"]==spec["workspace_id"]
            and run["issue_id"]==spec["issue_id"],"assignment changed")
    return card["status"]


def inspect(spec,task,read,guard):
    from first_episode import require
    import first_identity,role_window
    require(spec["enabled"] is False,"disabled inspection only")
    stage=assigned(spec,task,read)
    result=dict(task=task,assignment=stage,agent=spec["writer"],execution_permitted=False,
                media_access=False,reserved=False,bindings={})
    if stage!="in_progress":
        # release_guard.context requires actual work in progress. Never change issue state here.
        return dict(result,status="awaiting_active_assignment",guard_observed=False)
    for action in ("recording.claim","recording.produce"):
        actor,_,rules=guard.resolve(action)
        first_identity.verify(spec,actor,task,datetime.now(timezone.utc))
        require(all(row["action"]==action and all(row[k]==actor[k] for k in
                    ("workspace","issue","project","agent")) for row in rules),"foreign binding")
        result["bindings"][action]=len(rules)
    try:
        import first_bridge
        result["schedule"]=role_window.inventory(read,spec,task,**first_bridge.sources())
    except (ValueError,KeyError,TypeError,RuntimeError,OSError,subprocess.SubprocessError) as exc:
        result["schedule"]=dict(status="unconfirmed",error=type(exc).__name__)
    require(assigned(spec,task,read)==stage, "assignment changed during check")
    return dict(result,status="observed",guard_observed=True)


def main(pin):
    root=Path(__file__).resolve().parent
    if (sys.platform!="win32" or not sys.flags.isolated or not sys.flags.dont_write_bytecode
            or not sys.flags.no_site or root.name!="first-standby-"+pin[:16]):
        raise ValueError("isolated station only")
    files={p.name:sha256(p.read_bytes()).hexdigest() for p in root.iterdir()
           if p.is_file() and p.resolve(strict=True)==p and p.stat().st_nlink==1}
    if len(files)!=len(list(root.iterdir())) or sha256(json.dumps(files,sort_keys=True,
            separators=(",",":")).encode()).hexdigest()!=pin:
        raise ValueError("different release")
    sys.path.insert(0,str(root))
    import run_scope,first_handoff,first_release
    from first_episode import asset,load,require
    spec=first_release.baseline()
    spec.update(spec["roles_binding"],valid_from=first_handoff.START)
    ctx=run_scope.identity(Path.cwd(),os.environ)
    require(all(ctx[k]==spec[k] for k in ("issue_id","workspace_id")) and
            ctx["agent_id"]==spec["writer"], "foreign station")
    base=root.parent/"first-check-9b966f0d89754441"
    cfg=load(asset(base,dict(file="probe.json",sha256=PROBE)))
    require(all(cfg[k]==spec[k] for k in ("workspace_id","project_id","issue_id","writer","valid_until")),
            "different identity source")
    for key in ("guard_writer.py","cert.pem","endpoint.json"):
        asset(base,dict(file=key,sha256=cfg["files"][key]))
    first_release.recording_client()
    import guard_writer
    require(Path(guard_writer.__file__)==root/"guard_writer.py","wrong guard module")
    # Only the original, verified endpoint and CA are used. No host credential is packaged.
    guard_writer.ROOT=base
    ctx["temp"]=run_scope.scratch(ctx["cwd"])
    data=run_scope.capture(ctx["temp"],[sys.executable,"-IBS",str(root/"run_scope.py"),"_probe"])
    require(data==run_scope.PAYLOAD,"isolation check failed")
    def read(*args):
        return run_scope.native(ctx,*args)
    run_scope.check_run(ctx,read("issue","runs",ctx["issue_id"],"--active"))
    return dict(inspect(spec,ctx["id"],read,guard_writer),isolation=True,package=pin)


if __name__=="__main__":
    print(json.dumps(main(sys.argv[1]),sort_keys=True))
