"""Fixed local writers for native continuations. No command or module path in the plan."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import sys
from types import SimpleNamespace
from uuid import UUID

WRITERS = {
    "artifact.freeze": Path.home()/".config/authorization-guard/freeze_script.py",
    "cover.adopt": Path("D:/fanren-workspace/cover-guard/cover_index.py"),
    "episode.accept": Path.home()/"work/github-ghy/fanren-work/workflows/episode-delivery/workflow.py",
}


def require(ok):
    if not ok:
        raise PermissionError("missing or mismatched managed writer evidence")


def _load(action):
    path = WRITERS[action]
    require(path.is_absolute() and path.resolve(strict=True) == path)
    if action == "cover.adopt":
        require(os.name == "nt")
    if action == "episode.accept":
        definition = path.with_name("definition.py")
        require(definition.resolve(strict=True) == definition)
    before = sys.path[:]
    try:
        module = runpy.run_path(str(path))
    finally:
        sys.path[:] = before
    return module["execute" if action == "episode.accept" else "run"].__globals__


def _freeze(m, data, execution, guard, write):
    require(set(data)-{"attachment_comment"} == {"parent","attachment","sha","version"})
    m["guard"] = guard
    if write:
        plan, = m["run"]("plan", **data)
        require(guard.operation("artifact.freeze", plan, plan["project_id"]) == execution)
        m["run"]("freeze", **data)
    result = m["run"]("receipt", **data)
    require(result["execution"] == execution and result["comment"] and guard.valid_uuid(result["comment"])
            and result["guard_status"] in ("committed","writer_returned"))
    return result["comment"]


def _cover(m, data, execution, guard, write):
    require(set(data) == {"episode","version","comment","asset","previous_index"})
    previous = data.pop("previous_index")
    require(previous is None or guard.valid_hash(previous))
    result = m["run"]("plan", guard=guard, **data)
    if isinstance(result, list):
        plan, = result
        require(write and plan["previous_index"] == previous
                and guard.operation("cover.adopt", plan, plan["project_id"]) == execution)
        m["run"]("apply", guard=guard, **data)
        result = m["run"]("plan", guard=guard, **data)
    require(isinstance(result, dict) and result["status"] == "already_indexed")
    actor, _, rules = guard.resolve("cover.adopt")
    rule, = [r for r in rules if execution in r["executions"]]
    issue = m["native"](actor["workspace"], "issue", "get", actor["issue"])
    number = issue["identifier"].lower().replace("clou-", "clou", 1)
    require(re.fullmatch("clou[1-9][0-9]*",number))
    folder = m["HERE"].parent/(number+"-"+data["episode"].replace("-",""))/"inputs"
    raw = m["original"](folder,actor,data["episode"])
    require(m["digest"](raw) == result["index_sha"])
    cover = json.loads(raw)["cover"]
    require(cover.pop("approval_comment_id") == rule["authorization_source"]
            and cover.pop("quality_review_comment_id") == rule["review_ref"]["id"])
    subject = dict(operation_id=data["asset"],resource=data["episode"],version=data["version"],
                   issue_id=actor["issue"],project_id=actor["project"],workspace_id=actor["workspace"],
                   cover=cover,previous_index=previous)
    require(guard.operation("cover.adopt",subject,actor["project"]) == execution)
    return result["index_sha"]


def _episode(m, data, execution, guard, write):
    require(set(data) == {"state","evidence"} and re.fullmatch("sha256:[a-f0-9]{64}",data["evidence"]))
    state = Path(data["state"])
    root, path, source, version = m["project_code"](None)
    require(state.is_absolute() and state.resolve(strict=True) == state and state.is_file()
            and not state.is_relative_to(root))
    key = "owner_acceptance"
    decision = dict(choice="accept", evidence=data["evidence"])
    if write:
        with closing(sqlite3.connect(state.as_uri()+"?mode=rw",uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            run = m["read_run"](db,version)
            if key not in run["decisions"]:
                require(run["input"]["deliverable_kind"] == "episode_delivery"
                        and run["status"] == "WAITING_DECISION" and run["step"] == key
                        and run["decision"]["choices"]["accept"] == "accepted")
                definition, _ = m["project_definition"](path,source)
                run["decisions"][key] = decision
                m["next_step"](run,definition,"accepted")

                def guarded(action, subject, effect):
                    require(action == "episode.accept"
                            and guard.operation(action, subject, subject["project_id"]) == execution)
                    return guard.run_protected(action,subject,effect)

                m["writer"] = lambda: {"operation":guard.operation,"run_protected":guarded}
                m["accept_episode"](db,run,SimpleNamespace(project_root=None,**data))
    with closing(sqlite3.connect(state.as_uri()+"?mode=ro",uri=True)) as db:
        run = m["read_run"](db,version)
    require(run["decisions"][key] == decision and run["acceptance_execution"] == execution
            and run["step"] == "accepted" and run["status"] == "FINISHED")
    payload = run["input"]
    output = run["outputs"]["verify_result"]["result_sha256"]
    subject = dict(operation_id=run["task"], resource=payload["unit_id"], version=output,
                   owner_sha256=data["evidence"][7:],input_sha256=run["input_sha256"],
                   **{k:payload["multica"][k] for k in ("workspace_id","project_id","issue_id")})
    require(payload["deliverable_kind"] == "episode_delivery" and m["digest"](payload) == run["input_sha256"]
            and guard.operation("episode.accept",subject,subject["project_id"]) == execution)
    _, checks = m["project_definition"](path,source)
    require(checks["verify_result"](root,run)["result_sha256"] == output)
    return output


def _perform(action, inputs, execution, guard, write):
    require(action in WRITERS and isinstance(inputs,dict) and str(UUID(execution)) == execution
            and all(isinstance(v,str) or v is None for v in inputs.values()))
    apply = {"artifact.freeze":_freeze, "cover.adopt":_cover, "episode.accept":_episode}[action]
    result = apply(_load(action), dict(inputs), execution, guard, write)
    return sha256(json.dumps([action,execution,result],separators=(",",":")).encode()).hexdigest()


def execute(action, inputs, execution, guard):
    return _perform(action, inputs, execution, guard, True)


def reconcile(action, inputs, execution, guard):
    return _perform(action, inputs, execution, guard, False)
