"""One original lead decision, one project input writer. Never grants recording."""
import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID, uuid4

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from first_episode import asset, canonical, digest, load, require, uuid
import voice_catalog as catalog
import voice_sources as sources

PREFIX = "/note\n\nVOICE-INPUT-APPROVAL/1 "
FIELDS = ("source","spoken","mapping","tsv","reference_index")


def decision(spec, doc, ids):
    require(ids.keys()==doc["entries"].keys() and len(set(ids.values()))==len(ids)
            and all(UUID(uuid(x)).version==4 for x in ids.values()), "invalid or repeated input approval")
    return dict(scope=catalog.scope(spec), issuer=spec["lead"], mandate=spec["resource_mandate"],
                register=spec["voice_register"], purpose="internal_episode",
                valid_until=spec["valid_until"], execution_permitted=False,
                delegation=dict(member=uuid(spec["catalog_writer"]), operation="mac_private_disabled_inputs"),
                inputs={key:spec[key]["sha256"] for key in FIELDS},
                entries={name:dict(approval_id=ids[name],registry_id=e["registry_id"],
                                   revision=e["revision"],turns=e["turns"])
                         for name,e in doc["entries"].items()})


def records(spec, read):
    parent = spec["catalog_mandate"]["issue"]
    targets = {spec["resource_mandate"]["comment"],spec["voice_register"]["comment"],
               spec["catalog_mandate"]["comment"]}
    rows = read("issue","comment","list",parent,"--full")
    found = []
    for row in rows:
        if row["content"].startswith(PREFIX):
            body = load(row["content"][len(PREFIX):].encode())
            if body["scope"]["issue_id"]==spec["issue_id"] and body["scope"]["version"]==spec["version"]:
                found.append((row,body))
                targets.add(uuid(row["id"]))
                targets.update(uuid(v["approval_id"]) for v in body["entries"].values())
    require(len(found)<=1, "conflicting input decisions")
    for issue in (parent,spec["issue_id"]):
        items = rows if issue==parent else read("issue","comment","list",issue,"--full")
        roots = read("issue","comment","list",issue,"--roots-only","--summary")
        sources.check_stops(issue,items,roots,targets,preview=False)
    return found


def confirmed(spec, doc, read):
    (row,body), = records(spec,read)
    sources.available(row)
    parent = spec["catalog_mandate"]["issue"]
    require(row["author_type"]=="agent" and row["author_id"]==spec["lead"]
            and row["revision"]==1 and row["parent_id"] is None, "invalid input issuer")
    ids={name:e["approval_id"] for name,e in body["entries"].items()}
    expiry=body["valid_until"]
    signed=dict(spec,valid_until=expiry)
    require(row["content"]==PREFIX+canonical(decision(signed,doc,ids)).decode()
            and datetime.now(timezone.utc)<datetime.fromisoformat(spec["valid_until"])
            <=datetime.fromisoformat(expiry)<=datetime.fromisoformat(doc["valid_until"]),
            "input decision mismatch")
    run, = [r for r in read("issue","runs",parent) if r["id"]==uuid(row["source_task_id"])]
    sources.available(run)
    require(run["issue_id"]==parent and run["agent_id"]==spec["lead"] and run["status"]=="completed"
            and run["kind"]=="direct" and not run.get("trigger_comment_id")
            and datetime.fromisoformat(run["started_at"]) <= datetime.fromisoformat(row["created_at"])
            <= datetime.fromisoformat(run["completed_at"]), "unconfirmed input decision Run")
    pin = dict(comment=row["id"],sha256=digest(row["content"].encode()),valid_until=expiry)
    return pin, ids


def check_release(spec, folder, doc, read):
    pin, ids = confirmed(spec,doc,read)
    require(spec.get("input_approval")==pin, "wrong input approval receipt")
    for name,aid in ids.items():
        contract=load(asset(folder,spec["contracts"][name]))
        require(contract["speaker"]==name and contract["approval_id"]==aid, "unissued role input")


def inspect(spec,read,*,issuing=False):
    from first_cast import current_project
    current_project(spec,read)
    catalog.mandate(spec,read)
    rule=sources.policy(spec,spec["issue_id"])
    doc=catalog.readback(spec,read)
    if issuing:
        sources.audit(spec,rule,doc,read,metadata_only=True)
    else:
        sources.audit(spec,rule,doc,read)
    return doc


def issue(spec,read,post,task,expected):
    require(spec["enabled"] is False and spec["voice_register"]["sha256"]==expected, "wrong register")
    parent=spec["catalog_mandate"]["issue"]
    doc=inspect(spec,read,issuing=True)
    if records(spec,read):
        pin,_=confirmed(spec,doc,read)
        return dict(status="existing",**pin)
    card=read("issue","get",parent)
    run,=[r for r in read("issue","runs",parent,"--active") if r["agent_id"]==spec["lead"]]
    require(card["assignee_type"]=="agent" and card["assignee_id"]==spec["lead"]
            and card["status"]=="in_progress" and run["id"]==uuid(task) and run["status"]=="running"
            and run["issue_id"]==parent and run["workspace_id"]==spec["workspace_id"]
            and run["kind"]=="direct" and not run.get("trigger_comment_id"),"direct lead Run required")
    sources.available(run)
    ids={name:str(uuid4()) for name in doc["entries"]}
    body=PREFIX+canonical(decision(spec,doc,ids)).decode()
    key="voice-input-v1-"+digest(canonical(catalog.scope(spec)))
    require(len(body)<65536,"oversize input decision")
    reply=post("issue","comment","add",parent,"--content",body,"--idempotency-key",key)
    (row,_),=records(spec,read)
    require(row["id"]==uuid(reply["id"]) and row["author_type"]=="agent" and row["author_id"]==spec["lead"]
            and row["source_task_id"]==task and row["revision"]==1 and row["parent_id"] is None
            and row["content"]==body, "reconcile original input decision")
    return dict(status="awaiting_completed_run",comment=row["id"],sha256=digest(body.encode()),
                valid_until=spec["valid_until"])


def private(folder):
    require(folder.resolve(strict=True)==folder and folder.is_dir() and folder.stat().st_uid==os.getuid()
            and folder.stat().st_mode & 0o077==0, "private physical directory required")


def stage(spec,folder,read,*,verify=False):
    from first_inputs import prepare
    root=Path.home()/".multica/integrations"
    require(root.resolve(strict=True)==root and root.stat().st_uid==os.getuid()
            and root.stat().st_mode & 0o022==0, "untrusted staging root")
    require(spec["enabled"] is False and read("user","profile","get")["id"]==spec["catalog_writer"],
            "wrong input writer")
    private(folder)
    report=prepare(spec,folder,read)
    doc=inspect(spec,read)
    pin,ids=confirmed(spec,doc,read)
    require(pin["valid_until"]==spec["valid_until"] and report["execution_permitted"] is False
            and report["entries"].keys()==ids.keys(), "incomplete disabled handoff")
    for name,entry in report["entries"].items():
        entry["approval_id"]=ids[name]
    report.update(input_approval=pin, input_writer=spec["catalog_writer"])
    dst=root/("first-inputs-"+uuid(spec["issue_id"])+"-"+spec["version"])
    require(not verify or folder==dst,"wrong readback directory")
    files={spec[k]["file"]:asset(folder,spec[k]) for k in FIELDS}
    files["input-batch.json"]=canonical(report)
    require(len(files)==6,"duplicate input file")
    if not verify and not dst.exists():
        dst.mkdir(mode=0o700)
        private(dst)
        for key,blob in files.items():
            with (dst/key).open("xb") as f:
                f.write(blob)
    private(dst)
    require({f.name for f in dst.iterdir()}==set(files),"unexpected staged files")
    for name,blob in files.items():
        asset(dst,dict(file=name,sha256=digest(blob)))
    return dict(directory=dst.name,sha256=digest(files["input-batch.json"]),input_approval=pin,
                count=len(ids),execution_permitted=False)


def main():
    from first_release import baseline
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    sub.add_parser("issue").add_argument("--register",required=True)
    sub.add_parser("inspect")
    for mode in ("stage","verify"):
        sub.add_parser(mode).add_argument("directory",type=Path)
    args=parser.parse_args()
    spec=baseline()
    spec.update(spec["roles_binding"])
    require(sys.platform=="darwin" and sys.flags.isolated and sys.dont_write_bytecode,"Mac -IB required")
    exe="multica"
    if args.mode=="issue":
        home=Path.home()/".config/authorization-guard"
        require(home.resolve(strict=True)==home,"redirected Guard")
        sys.path.insert(0,str(home))
        import guard_writer
        task,token=guard_writer.native_identity()
        exe=os.environ["MULTICA_CLI_PATH"]
        marker=Path.cwd()/".multica/daemon_task_context.json"
        require(Path(exe).is_absolute() and marker.resolve(strict=True)==marker,"missing native context")
        ctx=load(marker.read_bytes())
        require(ctx["managed_by"]=="multica-daemon-task" and ctx["agent_id"]==spec["lead"]
                and ctx["issue_id"]==spec["catalog_mandate"]["issue"],"wrong lead workspace")
    else:
        require(not any(os.getenv(k) for k in ("MULTICA_TASK_ENV_FILE","MULTICA_TOKEN","MULTICA_TASK_ID")),
                "operator only")

    def cli(*cmd):
        env=os.environ.copy()
        if args.mode=="issue":
            require(guard_writer.native_identity()==(task,token),"stale Run")
            env.update(MULTICA_TASK_ID=task,MULTICA_TOKEN=token)
        return load(subprocess.check_output([exe,"--workspace-id",spec["workspace_id"],*cmd,
                    "--output","json"],env=env,timeout=45))

    if args.mode=="issue":
        return issue(spec,cli,cli,task,args.register)
    if args.mode=="inspect":
        doc=inspect(spec,cli)
        pin,ids=confirmed(spec,doc,cli)
        return dict(input_approval=pin,approval_ids=ids,execution_permitted=False)
    return stage(spec,args.directory.absolute(),cli,verify=args.mode=="verify")


if __name__=="__main__":
    print(canonical(main()).decode())
