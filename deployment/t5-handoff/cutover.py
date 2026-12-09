"""Apply one authorized relay policy under the existing Worker and gate locks."""
import argparse
from datetime import datetime, timezone
import fcntl
import grp
import json
import os
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import Readers, live_config, registry_for
from t5_handoff.enrollment import activate, save
from t5_handoff.observe import require, digest
from t5_handoff.routing import locked
from t5_handoff.workspace import record_workspace, narrow, handback

ROOT = Path("/var/lib/t5-handoff")
ROUTES = Path("/var/lib/t5-routing")


def install(registry, policy, previous, receipt, cursor):
    """The authority file is the sole mutable relay input. Publish denial before replacing it."""
    with locked(registry.routing):
        config = registry.config()
        path = Path(config["t5_relay_policy_file"])
        require(digest(json.loads(path.read_bytes())) == previous, "policy_changed")
        require(not policy.keys() - {"projects", "workspaces", "workspace_relays"}
                and not policy.get("workspace_relays", {}).keys() - {Readers.workspace}
                and not policy.get("projects", {}).keys() - config["approval_projects"].keys(), "unknown_project")
        draft = path.with_name(".candidate")
        save(draft, policy)
        os.chown(draft, 0, grp.getgrnam("decision-service").gr_gid)
        os.chmod(draft, 0o640)
        candidate = dict(config, t5_relay_policy_file=str(draft))
        state = registry.state()
        grants = {pid:registry.effective(candidate,pid) for pid in config["approval_projects"]}
        for pid, item in state["projects"].items():
            if not grants.get(pid) and item["mode"] in ("managed", "drain"):
                item["mode"] = "revoked"
        workspace = Readers.workspace
        rule = registry.rule_for(candidate, workspace)
        previous_cut = state.get("delegations", {}).get(workspace)
        if previous_cut and previous_cut["mode"] in ("managed","drain"):
            narrow(previous_cut, registry.rule_for(config, workspace), rule)
        if rule and rule["enabled"] and not (previous_cut and previous_cut["mode"] in ("managed","drain")):
            require(receipt and receipt["project_id"]=="*", "workspace_receipt_required")
        if receipt:
            pid = receipt["project_id"]
            require(receipt["workspace_id"] == Readers.workspace and receipt["instance_id"] == "tencent",
                    "reader_scope")
            if pid == "*" and receipt.get("handover_ref"):
                require(not rule or not rule["enabled"], "disable_before_handback")
                handback(state, workspace, receipt)
            elif pid == "*":
                record_workspace(state, workspace, rule, receipt, cursor, datetime.now(timezone.utc))
            else:
                require(grants.get(pid), "not_authorized")
                activate(state, pid, grants[pid], receipt, cursor, datetime.now(timezone.utc))
        # An interrupted commit can deny new work but cannot enable the new policy
        # with an old cutover. The next timer derives a fresh projection.
        save(registry.routing / "authority.json",dict(schema_version=1,expires_at=0,projects={}),0o644)
        save(registry.path,state)
        os.replace(draft,path)
        print(json.dumps(dict(cursor=cursor,policy_sha256=digest(policy))))


def main():
    from transport import Transport
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy", type=Path)
    parser.add_argument("--previous-sha256", required=True)
    parser.add_argument("--receipt",type=Path)
    args=parser.parse_args()
    receipt=json.loads(args.receipt.read_bytes()) if args.receipt else None
    with (ROOT/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with sqlite3.connect((ROOT/"state.db").as_uri()+"?mode=ro",uri=True) as db:
            cursor=db.execute("PRAGMA user_version").fetchone()[0]
            if receipt:
                with Transport(Readers()) as inbox:
                    page=inbox.mail("events",str(cursor))
                require(not page["events"] and not page["has_more"] and page["next_cursor"]==cursor,
                        "tail_changed")
                require(not db.execute("SELECT 1 FROM jobs WHERE (project=? OR project IS NULL OR ?='*') "
                                       "AND (stage IS NOT 'matched' OR error IS NOT NULL)",
                                       (receipt["project_id"],receipt["project_id"])).fetchone(),"inflight")
        install(registry_for(ROOT,ROUTES),json.loads(args.policy.read_bytes()),
                args.previous_sha256,receipt,cursor)


if __name__ == "__main__":
    main()
