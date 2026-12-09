"""Separate a revocable Decision Service grant from durable writer cutovers."""
from datetime import datetime, timezone
import json
import os
import tempfile
import time

from .observe import require, digest, Unverified
from .routing import locked
from .workspace import derive


def save(path, value, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        out.write(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())
        os.fchmod(out.fileno(), mode)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def migrate(old, pilots):
    """Import only exact historical hashes and ownership receipts, never permissions."""
    require(old["schema_version"] == 2, "invalid_migration")
    state = dict(schema_version=3, projects={}, history={}, pilots={}, workspaces={})
    for item in pilots:
        require(item["action"] == "t5-receipt-check" and item["endpoint"] == "accepted", "invalid_pilot")
        state["pilots"].setdefault(item["project_id"], {})[item["job_id"]] = item["payload_hash"]
    for pid, entry in old["projects"].items():
        require(all(state["pilots"][pid].get(k) == v for k,v in entry.get("pilot_jobs", {}).items()),
                "missing_pilot")
        if "standard" not in entry:
            require(entry["mode"] == "drain" and pid in state["pilots"], "unresolved_cutover")
            continue
        require(entry["old_writer_stopped"] is True and entry["cutover_ref"], "no_cutover")
        state["projects"][pid] = dict(generation=1, **{k:entry[k] for k in (
            "workspace_id","instance_id","mode","cutover_ref","standard")})
    return state


def activate(state, pid, grant, receipt, cursor, now):
    """Caller holds both locks and has read the complete original mailbox tail."""
    require(grant["project_id"] == pid and type(cursor) is int and cursor >= 0
            and receipt["workspace_id"] == grant["workspace_id"]
            and receipt["instance_id"] == grant["instance_id"]
            and receipt["project_id"] in (pid, "*")
            and (receipt["project_id"] == pid or grant["source"] == "workspace")
            and receipt["action"] == "business.approval-relay"
            and receipt["endpoint"] == "accepted" and receipt["recipient"] == "cloud-dot"
            and receipt["work_stopped"] is True and receipt["rest_stopped"] is True
            and receipt["cleared"] is True and receipt["ref"]
            and datetime.fromisoformat(receipt["stopped_at"]) <= now, "cutover_not_ready")
    prior = state["projects"].get(pid)
    if prior and prior["mode"] == "managed":
        require(prior["cutover_ref"] == receipt["ref"], "already_managed")
        return prior
    if prior:
        require(prior["mode"] == "returned" and prior["cutover_ref"] != receipt["ref"]
                and cursor >= prior["standard"]["after_cursor"]
                and now > datetime.fromisoformat(prior["standard"]["after_utc"]), "gap_unverified")
        state["history"].setdefault(pid, []).append(prior)
    entry = dict(workspace_id=grant["workspace_id"], instance_id=grant["instance_id"],
                 generation=prior["generation"]+1 if prior else 1, mode="managed",
                 cutover_ref=receipt["ref"], standard=dict(after_cursor=cursor, after_utc=now.isoformat()))
    state["projects"][pid] = entry
    return entry


class Registry:
    def __init__(self, root, routing, config, effective, *, workspace=None, rule_for=None, discover=None):
        self.rule_for = rule_for
        self.discover = discover
        self.workspace = workspace
        self.path = root / "cutovers.json"
        self.routing = routing
        self.config = config
        self.effective = effective

    def state(self):
        value = json.loads(self.path.read_bytes())
        require(value["schema_version"] == 3, "registry_invalid")
        return value

    def refresh(self, cursor, complete):
        # Only registered approval scopes, never the entire Multica directory.
        with locked(self.routing):
            state = self.state()
            before = digest(state)
            config = self.config()
            projects = {}
            for pid in config["approval_projects"]:
                # The service supports other instances, this launcher has one native reader.
                if self.workspace and config["approval_projects"][pid].get("workspace_id") != self.workspace:
                    continue
                try:
                    grant = self.effective(config, pid)
                    if not grant:
                        if pid in state["projects"] and state["projects"][pid]["mode"] in ("managed","drain"):
                            state["projects"][pid]["mode"] = "revoked"
                        continue
                    cut = state["projects"].get(pid)
                    if not cut and complete:
                        receipt = state["workspaces"].get(grant["workspace_id"])
                        if receipt and grant["source"] == "workspace":
                            cut = activate(state, pid, grant, receipt, cursor, datetime.now(timezone.utc))
                    if cut and cut["mode"] in ("managed", "drain") and all(
                            grant[k] == cut[k] for k in ("workspace_id", "instance_id")):
                        projects[pid] = grant
                except (KeyError, TypeError, ValueError, Unverified):
                    continue
            if before != digest(state):
                save(self.path, state)
            save(self.routing / "authority.json", dict(schema_version=1, projects=projects,
                                                       expires_at=int(time.time())+720), 0o644)

    def lookup(self, pid, job, request=None):
        state = self.state()
        if (job in state["pilots"].get(pid, {}) or pid in state["projects"]
                or self.workspace not in state.get("delegations", {})):
            return self.get(pid, job)
        return self.workspace_entry(pid, request)

    def workspace_entry(self, pid, request):
        state = self.state()
        record = state.get("delegations", {}).get(self.workspace)
        require(record and record["mode"] in ("managed","drain") and pid not in state["projects"],
                "workspace_not_managed")
        config = self.config()
        rule = self.rule_for(config, self.workspace)
        require(rule and digest(rule) == record["rule_hash"], "workspace_scope_changed")
        grant = self.discover(config, pid, rule, request)
        require(grant, "workspace_access_unverified")
        return dict(derive(record, rule, grant, pid), approval_id=request)

    def admit(self, pid, job, selected, operation):
        if "delegation_id" not in selected:
            return self.get(pid)
        # No native I/O while holding the route lock. Revalidate the exact rule
        # again inside the lock after the live membership and approver checks.
        current = self.workspace_entry(pid, selected["approval_id"])
        require(current == selected, "workspace_scope_changed")
        with locked(self.routing):
            rule = self.rule_for(self.config(), self.workspace)
            record = self.state()["delegations"][self.workspace]
            require(derive(record, rule, current, pid) == current
                    and job == "t5-" + digest([pid, selected["approval_id"]]), "workspace_scope_changed")
            relay = rule.get("relay_enabled", True) is True and current["mode"] == "managed"
            report = rule.get("report_enabled", True) is True
            require((relay or report) and (operation != "publish_result" or report)
                    and (operation != "reply_issue_thread" or relay), "workspace_write_revoked")
            path = self.routing / "authority.json"
            view = json.loads(path.read_bytes())
            require(view["schema_version"] == 1 and view["expires_at"] > time.time(), "authority_expired")
            expose = {k:current[k] for k in ("instance_id","workspace_id","project_id","actions",
                      "recipient","source","approvers","issue_base_url","eligible_after","delegation_id")}
            expose.update(relay_enabled=relay, report_enabled=report)
            prior = view["projects"].get(pid, {})
            jobs = set(prior.get("active_jobs", [])) if {k:v for k,v in prior.items() if k != "active_jobs"} == expose else set()
            jobs.add(job)
            view["projects"][pid] = dict(expose, active_jobs=sorted(jobs))
            save(path, view, 0o644)
        return current

    def release(self, pid, job):
        with locked(self.routing):
            path = self.routing / "authority.json"
            view = json.loads(path.read_bytes())
            item = view["projects"].get(pid, {})
            if job in item.get("active_jobs", []):
                item["active_jobs"].remove(job)
                if not item["active_jobs"]:
                    del view["projects"][pid]
                save(path, view, 0o644)

    def get(self, pid, job=None):
        state = self.state()
        config = self.config()
        pilots = state["pilots"].get(pid, {})
        cut = state["projects"].get(pid)
        if job in pilots or not cut:
            if job not in pilots:
                return None
            native = config["approval_projects"][pid]
            return dict(mode="observe", pilot_jobs=pilots, instance_id="tencent",
                        workspace_id=native["workspace_id"], recipient="cloud-dot",
                        approvers=native["approver_ids"], witness="g8-private-approval",
                        actions={"t5-receipt-check":{"endpoint":"accepted"}})
        grant = self.effective(config, pid)
        projected = json.loads((self.routing / "authority.json").read_bytes())
        require(grant and projected["schema_version"] == 1 and projected["expires_at"] > time.time()
                and projected["projects"].get(pid) == grant and cut["mode"] in ("managed", "drain")
                and all(grant[k] == cut[k] for k in ("workspace_id", "instance_id")), "authority_unavailable")
        entry = dict(grant, **dict(mode=cut["mode"], standard=cut["standard"], generation=cut["generation"],
                     cutover_ref=cut["cutover_ref"], old_writer_stopped=True, witness="g8-private-approval",
                     pilot_jobs=pilots))
        return entry
