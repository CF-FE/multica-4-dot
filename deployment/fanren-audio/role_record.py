"""Managed Mac entry. Bind an active owner Run to the approved recording slot."""
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import select
import subprocess
from uuid import NAMESPACE_URL, UUID, uuid5

from production_cycle.transport import checked_json
from production_cycle.selection import pinned_comment
from role_adapter import inspect, scopes
from role_first import binding, check_grant, check_retake, check_segments, digest, require
from role_package import command
from role_window import open_window, verify_window, return_window

COORDINATOR = "eca63181-1450-4c18-8e4f-038d0012b973"


def relay(bridge, task, authorize):
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("MULTICA_")}
    cmd = command(bridge, task["issue_id"], write=True)
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as proc:
        try:
            proc.stdin.write(json.dumps(task).encode()+b"\n")
            proc.stdin.flush()
            require(select.select([proc.stdout], [], [], 135)[0], "SSH response unknown; reconcile")
            line = proc.stdout.readline(16384)
            require(line.endswith(b"\n"), "no Win response; reconcile")
            message = json.loads(line)
            if "nonce" in message:
                require(set(message) == {"nonce", "dispatch"} and message["dispatch"] == digest(task)
                        and re.fullmatch("[a-f0-9]{64}", message["nonce"]), "invalid Win challenge")
                reply = dict(challenge=message, ticket=authorize())
                data, _ = proc.communicate(json.dumps(reply).encode()+b"\n", timeout=260)
                result = json.loads(data)
            else:
                result = message
                require(not proc.communicate(timeout=15)[0], "ambiguous Win response")
            require(proc.returncode == 0 and result["slot_id"] == task["slot_id"]
                    and result["registration_id"] == task["registration_id"], "unknown native result")
            return result
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise


class Owner:
    def __init__(self, root, release, issue):
        self.root, self.release, self.issue = root, release, issue
        self.config = config = scopes()
        self.profile = config["episodes"][issue]
        self.bridge = json.loads((root/"audio-speed-bridge/audio-speed-bridge.json").read_bytes())
        self.agent = os.environ.get("MULTICA_AGENT_ID")
        self.cli = os.environ.get("MULTICA_CLI_PATH", "")
        self.run = os.environ.get("MULTICA_TASK_ID", "")
        require(self.agent == config["owner"] and os.environ.get("MULTICA_TOKEN", "").startswith("mat_")
                and os.environ.get("MULTICA_TASK_CONFIG_ROOT") and Path(self.cli).is_absolute()
                and str(UUID(self.run)) == self.run, "authenticated owner Run required")

    def read(self, *args):
        return checked_json([self.cli, "--workspace-id", self.config["workspace_id"], *args, "--output", "json"])

    def controls(self):
        issue, config = self.issue, self.config
        require((self.root/"production/active").read_text().strip() == self.release.name, "release no longer active")
        project = self.read("project", "get", config["project_id"])
        card = self.read("issue", "get", issue)
        require(project["lead_id"] == card["assignee_id"] == self.agent
                and card["workspace_id"] == project["workspace_id"] == config["workspace_id"]
                and card["project_id"] == project["id"] == config["project_id"] and card["id"] == issue
                and card["status_category"] == "in_progress" and not card.get("archived_at")
                and not project.get("archived_at") and all(b["closed"] or
                (b["via"] == "stage" and b["identifier"] in self.profile["stage_exceptions"])
                for b in card["blocked_by"]), "project, stage or ownership changed")
        pin = self.profile.get("segments", self.profile.get("retake", self.profile))["grant"]
        notes = self.read("issue", "comment", "list", issue, "--since", "2026-12-13T06:30:00Z", "--full")
        rows = {c["id"]:c for c in notes}
        grant = pinned_comment(config["workspace_id"], issue, rows, pin)[1]
        if "retake" in self.profile:
            check_grant(config, issue, pinned_comment(config["workspace_id"], issue, rows, self.profile["grant"])[1])
            check_retake(config, issue, pinned_comment(config["workspace_id"],issue,rows,self.profile["retake"]["grant"])[1])
            if "segments" in self.profile:
                check_segments(config, issue, grant)
        else:
            check_grant(config, issue, grant)
        require(not any(c["id"] != grant["id"] and datetime.fromisoformat(c["created_at"]) >= datetime.fromisoformat(grant["created_at"])
                        and (c.get("author_id") == grant["author_id"]
                        or "FANREN-ROLE-REVOKE/1" in c["content"].splitlines()) for c in notes),
                "later member decision; reconcile scope")
        runs = self.read("issue", "runs", issue, "--active")
        current, = [r for r in runs if r["id"] == self.run]
        trigger = rows[current["trigger_comment_id"]]
        require(current["agent_id"] == self.agent and current["issue_id"] == issue and current["status"] == "running"
                and trigger["parent_id"] == pin["id"] and trigger["author_id"] == COORDINATOR
                and not trigger.get("deleted_at") and trigger["revision"] == 1
                and "record-role" in trigger["content"] and pin["id"] in trigger["content"],
                "expected directed owner Run under original grant")
        return trigger["id"], rows

    def post(self, issue, parent, content, key):
        row = self.read("issue", "comment", "add", issue, "--parent", parent, "--content", content,
                        "--idempotency-key", key)
        pin = dict(id=row["id"], parent_id=parent, sha256=sha256(content.encode()).hexdigest(),
                   author_type="agent", author_id=self.agent, run_id=self.run)
        notes = self.read("issue", "comment", "list", issue, "--thread", row["id"], "--full")
        pinned_comment(self.config["workspace_id"], issue, {n["id"]: n for n in notes}, pin)
        return row["id"]

    def take(self, slot):
        trigger, _ = self.controls()
        base = binding(self.config, self.issue, slot)
        require(base["grant_id"] == self.profile.get("segments", self.profile.get("retake", self.profile))["grant"]["id"],
                "slot outside active grant")
        coords = dict(base, owner_id=self.agent, run_id=self.run)
        window = open_window(self.read, self.post, coords)
        coords.update(window_id=window["id"])
        key = str(uuid5(NAMESPACE_URL, "first-dispatch/"+window["id"]))
        content = "/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(coords, sort_keys=True)
        dispatch = self.post(self.issue, trigger, content, key)
        task = dict(base, run_id=self.run, window_id=window["id"], dispatch_id=dispatch)

        def authorize():
            live = verify_window(self.read, coords)
            current, rows = self.controls()
            pin = dict(id=dispatch, parent_id=trigger, author_type="agent", author_id=self.agent, run_id=self.run,
                       sha256=sha256(content.encode()).hexdigest())
            pinned_comment(self.config["workspace_id"], self.issue, rows, pin)
            require(current == trigger and window == live, "native dispatch changed")
            return dict(task, owner_id=self.agent, window=window, verified_at=datetime.now(timezone.utc).isoformat())

        print(json.dumps(dict(slot=slot, dispatch=dispatch, window=window["id"])), flush=True)
        result = relay(self.bridge, task, authorize)
        require(result["status"] == "complete" and result["run_id"] == self.run,
                "unknown or rejected execution; reconcile same window without a retry")
        returned = return_window(self.read, self.post, coords, result)
        print(json.dumps(dict(slot=slot, returned=returned, pid=result["pid"], sha256=result["wav_sha256"],
                              speed_bps=(result.get("pace") or {}).get("actual_ratio_bps"),
                              disposition=result["disposition"],
                              integrity=(result.get("integrity") or {}).get("status"))), flush=True)


def record(root, release, issue, only=None):
    owner = Owner(root, release, issue)
    with (root/"production/.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        owner.controls()
        state = inspect(root, owner.cli, owner.config, issue)
        require(state["status"] == "adopted_existing", "reconcile original registration")
        for group in state["groups"]:
            for slot, target in group["targets"].items():
                require(all(c["status"] in ("complete", "unclaimed") for c in target.get("segments", {}).values()),
                        "unresolved segment; reconcile first")
                prior = target["claim"]
                if prior["status"] == "before_model":
                    require(slot == only and slot in group["eligible_slot_ids"], "review pre-model failure separately")
                    coords = dict(binding(owner.config, issue, slot), owner_id=owner.agent, run_id=prior["run_id"],
                                  window_id=prior["window_id"])
                    return_window(owner.read, owner.post, coords, prior)
                else:
                    require(prior["status"] in ("complete", "unclaimed"), "resolve prior claim first")
        eligible = [s for group in state["groups"] for s in group["eligible_slot_ids"]]
        if only:
            require(only in eligible, "slot unavailable; read original claim")
            eligible = [only]
        print(json.dumps(dict(issue=issue, eligible=eligible)), flush=True)
        for slot in eligible:
            owner.take(slot)

