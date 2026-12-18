"""Resume layout reservation only. Never create images, submit delivery or replace the dispatch."""
from contextlib import closing, contextmanager
from hashlib import sha256
from importlib import import_module
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from uuid import UUID

ROOT = Path.home()/".config/decision-service/fanren-cover"


def require(condition):
    if not condition:
        raise PermissionError("unverified cover handoff")


@contextmanager
def _load(revision, source):
    from . import production_manifest as manifest
    base = ROOT/"production"
    require(ROOT == manifest.ROOT and base.resolve() == base and
            manifest.read(base/"active").decode().strip() == revision)
    release = base/revision
    files = (*manifest.FILES, *("fanren-audio/pace/"+n for n in manifest.PACE_FILES))
    require(manifest.release_id((n, manifest.read(release/n)) for n in files) == revision)
    for name in ("cycle/settings.json", "releases/audio-independent-fa0a158/scripts/cover_outcome.py"):
        require(sha256(manifest.read(ROOT/name)).hexdigest() == manifest.DEPS[name])
    policy = json.loads(manifest.read(ROOT/"cover/policy.json"))
    settings = json.loads(manifest.read(ROOT/"cycle/settings.json"))
    require(Path(os.environ["MULTICA_CLI_PATH"]).resolve() == Path("/usr/local/bin/multica").resolve()
            and os.environ.get("MULTICA_TOKEN") and os.environ.get("MULTICA_TASK_CONFIG_ROOT"))
    old = list(sys.path)
    try:
        code = release/"fanren-cover"
        sys.path[:0] = [str(code),str(release),str(ROOT/"cycle"),str(ROOT/settings["scripts"]),str(ROOT/settings["runtime"])]
        for name in ("assets","cycle","cover_cycle","cover_outcome"):
            path = (ROOT/settings["scripts"] if name=="cover_outcome" else code)/(name+".py")
            require(Path(import_module(name).__file__).resolve() == path)
        writer = sys.modules["cover_cycle"]
        def no_lead_client():
            raise PermissionError("designer cannot use a lead connection")
        with closing(sqlite3.connect((ROOT/"source.sqlite3").as_uri()+"?mode=ro", uri=True)) as db:
            yield writer.Host(ROOT, sys.modules["cover_outcome"], policy, source, db, no_lead_client), sys.modules["cycle"]
    finally:
        sys.path[:] = old


class BoundClaim:
    def __init__(self, action, inputs, execution, guard):
        require(action=="cover.claim" and set(inputs)=={"source","dispatch","release"}
                and all(isinstance(v,str) for v in inputs.values())
                and re.fullmatch("[0-9a-f]{64}",inputs["release"])
                and all(str(UUID(x))==x for x in (execution,inputs["source"],inputs["dispatch"]))
                and execution==guard.execution and guard.plan["inputs_sha"]==sha256(
                    json.dumps(inputs,sort_keys=True,separators=(",",":")).encode()).hexdigest())
        self.inputs, self.execution, self.guard = inputs, execution, guard

    def verify(self, host, row):
        ctx = self.guard.rt.context
        require(host.agent==host.policy["designer"]==ctx.agent_id and host.issue==ctx.issue_id
                and host.run==ctx.run_id and host.parent==ctx.parent_id
                and host.source==row["source"]==self.inputs["source"]
                and row["dispatch"]==self.inputs["dispatch"] and row["data"]["plan"]["method"]=="layout")
        if host.parent != row["dispatch"]:
            trigger = host.thread.comments[host.parent]
            require(trigger["author_id"]==host.policy["lead"] and trigger["author_type"]=="agent"
                    and trigger["revision"]==1 and not trigger.get("deleted_at")
                    and trigger["issue_id"]==host.issue and trigger.get("source_task_id")
                    and host.thread.in_scope(trigger))
        require(self.guard.operation("cover.claim",self.cycle.claim_subject(row),
                                     host.policy["project"]) == self.execution)

    def perform(self, write):
        with _load(self.inputs["release"], self.inputs["source"]) as (host, cycle):
            self.cycle = cycle
            row = host.slots.get(host.source)
            require(row and row["state"] in ("posted","claimed","delivered"))
            self.verify(host,row)
            host.reconcile(row)
            if write and row["state"]=="posted":
                require(host.policy["enabled"])
                def protect(subject, effect):
                    require(subject==cycle.claim_subject(row))
                    return self.guard.run_protected("cover.claim",subject,effect)
                host.slots.protect = protect
                host.claim(continuation=self)
            current = host.slots.get(host.source)
            self.verify(host,current)
            receipt = self.guard.receipt()
            require(current["state"] in ("claimed","delivered") and current["claimant"]
                    and receipt["status"] in ("committed","writer_returned")
                    and current["claimant"]==receipt["task"])
            return cycle.digest([self.execution,current["source"],current["dispatch"],current["claimant"]])


def execute(action, inputs, execution, guard):
    return BoundClaim(action, inputs, execution, guard).perform(True)


def reconcile(action, inputs, execution, guard):
    return BoundClaim(action, inputs, execution, guard).perform(False)
