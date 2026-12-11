"""Fanren owner Run: resume one approved audio action using original receipts only."""
import argparse
import fcntl
import json
import os
import sqlite3
import subprocess
import sys
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import UUID


class Conflict(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Conflict(message)


def successor(prior, registration, permit, review, direction):
    """Use one stable question per predecessor, even across changed prompts and Runs."""
    value = deepcopy(prior)
    facts = value["facts"]
    require(facts["segments"] == [facts["line_text"]] and
            len(facts["speed_standard"]["slots"]) == 1, "not a whole-turn profile")
    direction = direction.strip()
    require(direction and direction != facts.get("retake_instruction", "").strip()
            and direction != facts.get("speed_adjustments", {}).get("0", "").strip(),
            "a new performance direction based on this review is required")
    key = "speed-" + registration
    facts.pop("prior_direct_outcome", None)
    facts.update(action_authorization_ref=permit, defect_ref=review,
                 max_generation_per_segment=1, retake_instruction=direction,
                 speed_adjustments={"0": direction})
    value.update(question_key=key, target_version=key, prior_registration_id=registration,
                 question="根据上版同槽独审的语速实测，是否按本轮调整方向完整重录一次？",
                 native_action_ref=None, evidence_refs=[permit, review], case_refs=[],
                 recheck_at=None, recheck_condition=None, retest_links=[], bank_ids=None,
                 recall="auto")
    return value


def advance(host, prior, direction):
    existing = host.find_successor(prior)
    if existing:
        return host.resume(existing)
    plan = host.plan(prior, direction)
    return host.resume(host.freeze(plan))


def dispatch(host, coords):
    """Never redispatch a native intent after an interrupted or unknown submission."""
    state = host.check(coords)
    if state["status"] != "unclaimed":
        return state
    require(host.ticket(coords["registration_id"]), "no live managed ticket")
    window = host.open_window(coords)
    if not window:
        return dict(coords, status="waiting_window")
    comment = host.dispatch_marker(coords, window)
    try:
        host.execute(coords, comment)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        recovery = host.check(coords)
        if recovery["status"] != "complete":
            return dict(recovery, status="reconcile", dispatch=comment, error=str(exc)[:320])
        return recovery
    result = host.check(coords)
    if result["status"] == "unclaimed":
        return dict(result, status="reconcile", dispatch=comment)
    return result


def checked_json(command, data=None, timeout=60, *, check_ledger=False):
    proc = subprocess.run(command, input=data, text=True, capture_output=True, timeout=timeout)
    if proc.returncode and not (check_ledger and proc.returncode == 2):
        # Never copy a credential-bearing subprocess command or raw stderr into a comment.
        reason = next((marker for marker in (
            "pilot service connection failed; retry the original checkpoint",
            "the pilot registration was already frozen with a different input",
            "prior result was not current and available before this decision",
            "the prior failure already has a successor registration",
            "registration receipt is pending", "prior result is outside the accepted pilot project",
            "the project launcher could not read the original speed ticket",
            "no current speed execution ticket for the exact registration",
            "SSH Mac authority readback timed out",
            "native Issue, Run or scheduling read failed",
            "the current original GPU window is closed",
            "the original GPU window has no explicit lifetime, has not started or expired",
            "timed out after 25 seconds", "Connection timed out", "Permission denied",
            "inactive, unavailable or inconsistent native Run context",
        ) if marker in proc.stderr), "verify original receipt")
        raise Conflict(f"{Path(command[0]).name} exited {proc.returncode}, {reason}")
    raw = proc.stdout.strip()
    if raw.startswith("Comment added to issue "):
        raw = raw.partition("\n")[2]
    result = json.loads(raw)
    if proc.returncode:
        require(result.get("status") in ("reconcile", "terminal_rejected"), "unverified ledger reply")
    return result


class ReadClient:
    """Bound a connection failure before an authenticated read. No write transport."""
    def __init__(self, client):
        self.client = client

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def request(self, method, url, **kwargs):
        import httpx
        require(method == "GET", "write through original registrar only")
        for attempt in range(2):
            try:
                return self.client.request(method, url, **kwargs)
            except (httpx.ConnectTimeout, httpx.ConnectError, httpx.ReadTimeout,
                    httpx.ReadError, httpx.RemoteProtocolError) as error:
                if attempt:
                    raise Conflict(f"Decision Service GET {type(error).__name__}; check original registration") from error
            except httpx.RequestError as error:
                raise Conflict(f"original service read failed ({type(error).__name__}); reconcile original registration") from error


class Owner:
    def __init__(self, root, pilot, bridge, runtime, registration):
        self.root, self.pilot, self.bridge, self.runtime = root, pilot, bridge, runtime
        self.bridge_config = json.loads((root / "audio-speed-bridge/audio-speed-bridge.json").read_bytes())
        self.cli, self.run, self.agent = bridge.transport(self.bridge_config["authority_bridge"]).task_identity()
        self.select(registration)
        p = pilot.policy
        require(self.agent == p["lead_id"] == self.bridge_config["owner_id"], "wrong owner")
        project = self.native("project", "get", p["project_id"])
        require(project["workspace_id"] == p["workspace_id"] and project["lead_type"] == "agent"
                and project["lead_id"] == self.agent and not project.get("archived_at"), "lead changed")
        self.assert_run()

    def assert_run(self):
        runs = self.native("issue", "runs", self.issue, "--active")
        current = next((r for r in runs if r["id"] == self.run), None)
        require(current and (current["agent_id"], current["issue_id"], current["status"]) ==
                (self.agent, self.issue, "running"), "original active owner Run required")
        trigger = current.get("trigger_comment_id")
        self.parent = trigger or self.site.origin.parent_comment_id
        row = self.thread.comments.get(self.parent)
        require(row and self.thread.in_scope(row), "Run trigger outside original thread")
        card = self.native("issue", "get", self.issue)
        require(card["project_id"] == self.site.project_id and not card.get("archived_at")
                and card["status"] not in ("done", "cancelled", "canceled"), "inactive or moved card")

    def select(self, registration):
        with self.pilot.rules.transaction() as conn:
            prep, _, data = self.pilot.state(conn, registration)
        site = self.runtime.Site.model_validate(data)
        require(site.sample_kind == "natural" and site.scene == "audio.targeted-rework"
                and site.project_id == self.pilot.policy["project_id"]
                and site.workspace_id == self.pilot.policy["workspace_id"]
                and site.task_id == getattr(self, "issue", site.task_id)
                and prep["producer_id"] == self.agent and prep["reviewer_id"] != self.agent,
                "foreign registration, producer or reviewer")
        self.site, self.issue, self.prep = site, site.task_id, prep
        self.thread = self.pilot.thread(site)

    def native(self, *argv):
        return checked_json([self.cli, "--workspace-id", self.site.workspace_id, *argv, "--output", "json"])

    def post(self, key, body):
        self.assert_run()
        matches = [r for r in self.thread.comments.values() if r["content"] == body
                   and r["author_type"] == "agent" and r["author_id"] == self.agent]
        require(len(matches) <= 1, "duplicate native evidence")
        if matches:
            row = matches[0]
        else:
            row = self.native("issue", "comment", "add", self.issue, "--parent", self.parent,
                              "--content", body, "--idempotency-key", key)
        self.thread = self.pilot.thread(self.site)
        actual = self.thread.comments.get(row["id"])
        require(actual and actual["content"] == body and actual["author_id"] == self.agent
                and actual["revision"] == 1 and self.thread.in_scope(actual), "original receipt differs")
        return actual

    def note(self, key, fields):
        return self.post(key, "/note\n\nFANREN-ADR005\n" + json.dumps(fields, ensure_ascii=False, sort_keys=True))

    def find_successor(self, prior):
        with self.pilot.rules.transaction() as conn:
            items = conn.execute("""SELECT id FROM fanren_outcome_units
                                    WHERE json_extract(snapshot,'$.prior_registration_id')=?""",
                                 (prior,)).fetchall()
        require(len(items) <= 1, "ambiguous successor: reconcile the original unit")
        return items[0]["id"] if items else None

    def plan(self, prior, direction):
        profile = self.profile("managed_speed_renewal")
        require(len(direction.strip()) <= 4096, "performance instruction too long")
        from audio_speed_renewal import carried_standard
        standard, _ = carried_standard(self.thread, prior, self.prep)
        require(len(standard["slots"]) == 1 and standard["slots"][0]["slot_id"] == profile["slot_id"],
                "the original measurement slot differs from the installed profile")
        state = self.pilot.current(prior, "/outcome")
        require(state["status"] == "not_met" and state["reference"]["registration_id"] == prior,
                "waiting for confirmed independent failure")
        reference = state["reference"]
        exact = self.pilot.current(prior, "/outcome/observations/" + str(reference["revision"]))
        require(exact["current"] is True and exact["reference"] == reference, "observation superseded")
        review = self.thread.reference(exact["observation"]["verification"]["event_id"])
        permit = self.pilot.policy["audio_speed_renewal"]
        source = f"multica:{self.site.origin.instance_id}:{permit['issue_id']}:comment:{permit['comment_id']}"
        original = self.site.model_dump()
        original["facts"]["speed_standard"] = standard
        draft = successor(original, prior, source, review, direction)
        site = self.runtime.Site.model_validate(draft)
        proof = self.runtime.speed_authorization(self.pilot, self.pilot.thread(site),
                                                  datetime.now(timezone.utc).isoformat())
        with self.pilot.rules.transaction() as conn:
            row = conn.execute("SELECT registration_id FROM fanren_audio_authorization_uses WHERE origin_ref=?",
                               (proof["authority_key"],)).fetchone()
        require(row is None, "same failed artifact already has an allowance; reconcile its original registration")
        return draft, reference

    def freeze(self, plan):
        draft, reference = plan
        existing = [(cid, f) for cid, f in self.thread.matching("prepare", self.agent)
                    if f.get("artifact_version") == draft["target_version"]]
        require(len(existing) <= 1, "ambiguous preparation")
        if existing:
            fields, _ = self.thread.receipt(existing[0][0], "prepare", self.agent)
            saved = fields["audio_scope"]
            draft["facts"]["speed_adjustments"] = saved["speed_adjustments"]
            draft["facts"]["retake_instruction"] = saved["retake_instruction"]
        body = dict(kind="prepare", unit_id=draft["unit_id"], execution_started=False,
                    artifact_version=draft["target_version"], goal_scope=draft["goal_scope"],
                    criterion=draft["success_criteria"], acceptance_node=draft["acceptance_node"],
                    producer_id=self.agent, reviewer_id=self.prep["reviewer_id"],
                    audio_scope=self.runtime.audio_scope(draft["facts"]))
        if existing:
            require(fields == body, "existing preparation scope differs")
            row = self.thread.comments[existing[0][0]]
        else:
            row = self.note("prepare-" + draft["question_key"], body)
        draft.update(native_ref=self.thread.reference(row["id"]), observed_at=row["created_at"],
                     evidence_ready_at=row["created_at"])
        draft["evidence_refs"].append(draft["native_ref"])
        check = self.pilot.audio_approval_check(dict(snapshot=draft, prepare_comment_id=row["id"]))
        require(check.get("status") == "verified" and
                check.get("managed_ticket", {}).get("ticket_kind") == "managed_speed_renewal",
                "source, authority or reservation changed before registration")
        return self.register(draft, row["id"], reference)

    def register(self, draft, comment, reference):
        result = self.launch("pilot-register", value=dict(snapshot=draft, prepare_comment_id=comment,
                                                          source_reference=reference))
        return result["target_receipt"]["target"]["registration_id"]

    def launch(self, *argv, value):
        self.assert_run()
        return checked_json([str(self.root / "run"), *argv], json.dumps(value, ensure_ascii=False), timeout=180)

    def resume(self, reg):
        self.select(reg)
        self.assert_run()
        with self.pilot.rules.transaction() as conn:
            prep, selected, snapshot = self.pilot.state(conn, reg)
            target = conn.execute("""SELECT receipt FROM fanren_outcome_outbox
                                    WHERE id=? AND operation='target'""", (reg,)).fetchone()
        if target and target["receipt"] and self.site.prior_registration_id:
            frozen = json.loads(target["receipt"])["target"]
            facts = self.site.facts
            slot = f"T{facts['segment_id'][1:]}_000_{len(facts['line_text']):03d}"
            coords = dict(workspace_id=self.site.workspace_id, project_id=self.site.project_id,
                          issue_id=self.issue, registration_id=reg, slot_id=slot,
                          target_revision=frozen["registration_revision"])
            state = self.check(coords)
            if state["status"] != "unclaimed":
                return state
        if self.site.question_key == "speed-" + str(self.site.prior_registration_id):
            self.profile("managed_speed_renewal")
        if not target or not target["receipt"]:
            require(self.site.question_key == "speed-" + str(self.site.prior_registration_id),
                    "original registration needs recovery through its own route")
            snapshot["facts"].pop("prior_direct_outcome", None)
            require(self.register(snapshot, prep["comment_id"], selected) == reg, "registration mismatch")
        current = self.pilot.confirmed_registration(reg)
        if current["first_effective_action"]:
            return dict(status="already_executed", registration_id=reg)
        if not current["application"]:
            require(self.site.question_key == "speed-" + str(self.site.prior_registration_id)
                    and prep["audio_authorization"]["role"] == "speed_renewal",
                    "original owner adoption required")
            require(current["decision"] and current["decision"]["selected_candidate_id"] == "retake-segment",
                    "hold: no approved retake recommendation")
            frozen = self.pilot.current(reg, "/outcome")
            require(frozen["status"] == "pending" and frozen["target"]["registration_id"] == reg,
                    "target is closed or was replaced")
            revision = frozen["target"]["registration_revision"]
            adoption = dict(kind="adoption", unit_id=self.site.unit_id, artifact_version=self.site.target_version,
                            candidate_id="retake-segment", registration_id=reg, registration_revision=revision)
            note = self.note("adopt-" + reg, adoption)
            record = dict(kind="application", task_id=self.issue, unit_id=self.site.unit_id,
                          artifact_version=self.site.target_version, revision=1,
                          observed_at=note["created_at"], evidence_refs=[self.thread.reference(note["id"])],
                          selection="recommended", effective_candidate_id="retake-segment",
                          reason="采用原卡独审确认的语速优化方案，沿原授权仅执行一次。")
            self.launch("record", reg, value=record)
        return self.ready(reg)

    def ticket(self, reg):
        item = self.pilot.speed_ticket(reg)
        require(item and item.get("ticket_kind") in ("managed_speed_renewal", "managed_private_retake")
                and item["registration_id"] == reg and item["issue_id"] == self.issue
                and item["producer_id"] == self.agent and len(item["slot_ids"]) == 1,
                "ticket unavailable or outside the managed continuation")
        return item

    def ready(self, reg):
        ticket = self.ticket(reg)
        coords = {k: ticket[k] for k in ("workspace_id", "project_id", "issue_id", "registration_id",
                                         "target_revision")}
        coords["slot_id"] = ticket["slot_ids"][0]
        self.profile(ticket["ticket_kind"])
        self.bridge.managed.checked_ticket(self.bridge_config, coords, ticket)
        return dispatch(self, coords)

    def bridge_call(self, operation, coords, *extra):
        return checked_json([sys.executable, "-I", "-B", str(self.root / "audio-speed-bridge/audio_speed_bridge.py"),
                             "mac", operation, self.issue, coords["registration_id"],
                             str(coords["target_revision"]), coords["slot_id"], *extra],
                            timeout=90 if operation == "check" else 1500, check_ledger=operation == "check")

    def check(self, coords):
        state = self.bridge_call("check", coords)
        require(all(state.get(k) == v for k, v in coords.items()), "foreign slot ledger")
        return state

    def open_window(self, coords):
        schedule = self.bridge_config["schedule"]
        rows = self.native("issue", "comment", "list", schedule["issue_id"], "--thread",
                           schedule["thread_id"], "--full")
        try:
            return self.bridge.current_window(rows, schedule, dict(coords, run_id=self.run))
        except ValueError as exc:
            if str(exc) in ("the current original GPU window is closed",
                            "the current GPU0 window belongs to a different native Run, registration or slot",
                            "no machine-readable GPU0 handoff in the original scheduling thread"):
                return None
            raise

    def dispatch_marker(self, coords, window):
        line = self.bridge.marker(dict(coords, run_id=self.run), window["window_id"])
        prefix = " ".join(line.split()[:4]) + " "
        require(not any(r["author_id"] == self.agent and any(s.startswith(prefix) for s in r["content"].splitlines())
                        for r in self.thread.comments.values()), "prior dispatch exists; reconcile it before retry")
        note = self.post("dispatch-" + self.bridge.action_key(coords), "/note\n\n" + line)
        require(note["source_task_id"] == self.run, "dispatch belongs to another Run")
        return note["id"]

    def execute(self, coords, comment):
        return self.bridge_call("run", coords, comment)

    def cutover(self):
        active = self.pilot._managed_audio_catalog()
        require(active is not None, "managed registration disabled")
        return active[2]

    def profile(self, kind):
        from audio_managed_profiles import catalog
        public = catalog(self.bridge_config, self.issue)
        start = public["enabled_at"]
        require(start and start == self.cutover()
                and self.runtime.instant(start) <= datetime.now(timezone.utc), "automatic enrollment is closed")
        f = self.site.facts
        rows = [p for p in public["profiles"] if p["unit_id"] == self.site.unit_id
                and p["voices"].get(kind) == f["voice_reference"]
                and p["transcript_revision"] == f["transcript_revision"]
                and p["transcript_sha256"] == f["transcript_sha256"]
                and p["line_sha256"] == sha256(f["line_text"].encode()).hexdigest()]
        require(len(rows) == 1, "missing or ambiguous original execution profile")
        return rows[0]

    def followup(self, reg):
        """One terminal-task wakeup per verified source. A wakeup is never a grant."""
        current = self.pilot.confirmed_registration(reg)
        if current["first_effective_action"]:
            if self.find_successor(reg):
                return {"status": "already_continued"}
            state = self.pilot.current(reg, "/outcome")
            if state["status"] != "not_met":
                return {"status": "no_speed_failure"}
            self.profile("managed_speed_renewal")
            ref = state["reference"]
            item = self.pilot.current(reg, "/outcome/observations/" + str(ref["revision"]))
            if not item["current"] or item["reference"] != ref or item["observation"]["outcome"] != "not_met":
                return {"status": "outdated"}
            if self.runtime.instant(item["observation"]["recorded_at"]) <= self.runtime.instant(
                    self.cutover()):
                return {"status": "historical"}
            review = item["observation"]["verification"]["event_id"]
            verified, _ = self.thread.receipt(review, "verification", self.prep["reviewer_id"])
            if verified.get("checks", {}).get("target_defect") != "fail" or not verified.get("speed_measurement"):
                return {"status": "not_speed"}
            action = "renew"
            instruction = ("读回该版测量和原独审，按原角色和语境拟定实质调整后的完整演绎提示，"
                           "写入本人工作目录的 UTF-8 文件。执行下列命令，末尾加 --direction-file 该文件。")
        elif current["application"] and current["application"]["effective_candidate_id"] == "retake-segment":
            issued = self.pilot.speed_ticket(reg)
            if not issued or issued.get("ticket_kind") not in self.bridge.managed.KINDS:
                return {"status": "not_ready"}
            self.profile(issued["ticket_kind"])
            action = "resume"
            instruction = "沿原登记查询现有认领，承接已采用的一次原槽执行。"
        else:
            return {"status": "no_application"}
        key = f"FANREN-CYCLE/1 {action} {reg}"
        previous = self.native("issue", "wakeup", "list", self.issue)
        matches = [r for r in previous if r.get("agent_id") == self.agent and
                   r.get("source_agent_id") == self.agent and (r.get("instruction") or "").split("\n")[0] == key]
        if matches:
            return dict(status="existing_wakeup", wakeup=matches[0]["id"])
        text = (key + "\n先核源 Run " + self.run + " 与该登记的在途和结果。源 Run 仍在办时只核账，"
                "已完成则核原 Job 与回程，不重录、不重派。\n" + instruction + "\n" + str(self.root / "audio-cycle") + " " + action + " " + reg +
                "\n按随包单集音频 V2 接续办理。waiting_window 由你沿 11-05 原排程核在途并取得合法实窗，"
                "再以返回的本版登记号执行 resume。已执行则沿原号核账交件。同一失败件只办一次，"
                "核回 Job、归窗、同版执行和具名独审。未知先核原号。")
        result = self.native("issue", "wakeup", "create", self.issue, "--agent-id", self.agent,
                             "--parent", self.parent, "--kind", "event", "--mode", "once",
                             "--event", "task.completed,task.failed,task.cancelled", "--task-id", self.run,
                             "--expires-in", "10m", "--on-timeout", "wake", "--instruction", text)
        matches = [r for r in self.native("issue", "wakeup", "list", self.issue)
                   if r["agent_id"] == self.agent and r["source_agent_id"] == self.agent
                   and r.get("filter_task_id") == self.run and r["instruction"] == text]
        require(len(matches) == 1 and matches[0]["id"] == result["id"], "verify original wakeup")
        return dict(status="scheduled", wakeup=result["id"], registration_id=reg)


def eligible_event(root, reg, policy):
    """Ignore non-audio writes, old cards and unrelated receipts before any remote call."""
    if os.environ.get("MULTICA_AGENT_ID") != policy["lead_id"]:
        return False
    with sqlite3.connect((root/"source.sqlite3").as_uri()+"?mode=ro", uri=True) as db:
        row = db.execute("""SELECT snapshot FROM fanren_outcome_units WHERE id=?""", (reg,)).fetchone()
        if not row:
            return False
        unit = json.loads(row[0])
        if unit["scene"] != "audio.targeted-rework" or unit["project_id"] != policy["project_id"]:
            return False
        cfg = json.loads((root/"audio-speed-bridge/audio-speed-bridge.json").read_bytes())
        active = cfg.get("audio_managed_profiles") or {}
        start = active.get("enabled_at")
        if not start or datetime.fromisoformat(start) > datetime.now(timezone.utc):
            return False
        return any((unit["task_id"], unit["unit_id"]) == (item["issue_id"], item["unit_id"])
                   for item in active["bindings"])


def load_runtime(root, settings, scripts):
    sys.path[:0] = [str(scripts), str(root / settings["runtime"]), str(root / "audio-speed-bridge")]
    import cover_outcome as runtime
    # The registrar imports functions by value from its own older policy module.
    # This one-shot CLI must load the bridge's different module under the same name.
    sys.modules.pop("audio_exact_policy", None)
    sys.path.insert(0, str(root / "audio-speed-bridge"))
    import audio_speed_bridge as bridge
    require(bridge.ENTRY == root / "audio-speed-bridge/audio_speed_bridge.py", "bridge import mismatch")
    return runtime, bridge


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("after", "renew", "resume", "inspect"))
    parser.add_argument("registration", type=UUID)
    parser.add_argument("--direction-file", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    # Deployment holds this path in a release-owned file, not in Issue input.
    settings = json.loads((root / "cycle/settings.json").read_bytes())
    require(settings["enabled"] is True, "owner automation disabled")
    scripts = (root / settings["scripts"]).resolve(strict=True)
    require(scripts.is_relative_to(root / "releases") and scripts.name == "scripts", "unexpected registrar")
    runtime, bridge = load_runtime(root, settings, scripts)
    os.environ["DECISION_PROJECT_TOKEN"] = os.environ["DECISION_AGENT_TOKEN"]
    os.environ["DECISION_PROJECT_SERVICE_URL"] = settings["service"]
    config = json.loads((root / "binding.json").read_bytes())
    policy = json.loads((root / "pilot.json").read_bytes())
    reg = str(args.registration)
    if args.action == "after" and not eligible_event(root, reg, policy):
        return
    locks = root / "cycle/locks"
    locks.mkdir(mode=0o700, exist_ok=True)
    with runtime.project_client() as client, (locks / (reg+".lock")).open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pilot = runtime.Pilot(config, root / "source.sqlite3", policy, ReadClient(client), read_only=True)
        host = Owner(root, pilot, bridge, runtime, reg)
        if args.action == "after":
            result = host.followup(reg)
        elif args.action == "renew":
            require(args.direction_file is not None, "owner direction file is required")
            result = advance(host, reg, args.direction_file.read_text(encoding="utf-8"))
        elif args.action == "inspect":
            result = {"issue": host.issue, "unit": host.site.unit_id, "successor": host.find_successor(reg),
                      "outcome": pilot.current(reg, "/outcome")["status"]}
        else:
            result = host.resume(reg)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.exit("audio-cycle: " + str(error)[:480])
