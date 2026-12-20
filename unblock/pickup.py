"""Find new gaps across one workspace. Only the appointed coordinator can be nudged."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from urllib.parse import urlencode

from .appointment import bind_appointment, read_appointment
from . import continuation
from .ledger import NotificationNotSent, reconcile, reconcile_existing
from .native import (NativeSource, NativeSourceError, NativeHTTP, NativeHTTPError, _id, _time,
                     _INCOMPLETE_COMMENTS, _MARKER)
from .pickup_signals import ACTIVE, TERMINAL, _mentions, find_signal
from .wakeup_gate import gate
from .__main__ import scope_key

try:
    from multica_backend.issue_checklist import parse, evaluate, START, END
except ModuleNotFoundError as exc:
    if exc.name != "multica_backend":
        raise
    from mcp.multica_backend.issue_checklist import parse, evaluate, START, END

GRACE = timedelta(minutes=3)
CATEGORIES = {"in_progress", "in_review", "todo"}
_CLOUD_MARKER = re.compile(r"dot-wakeup\.v1:[0-9a-f]{64}")
_RUN_END_EVENTS = {"task.completed", "task.failed", "task.cancelled"}
FIELDS = ("instance_id", "workspace_id", "expected_user_id", "origin", "cli_profile",
          "cli_path", "allow_private_http", "appointment_ssh_config")


def require(ok, reason="invalid_native_response"):
    if not ok:
        raise NativeSourceError(reason)


def visible_project(project, workspace):
    return (project.get("workspace_id") == workspace and project["archived_at"] is None
            and project.get("visibility") == "workspace" and project.get("status") not in
            {"paused", "cancelled", "closed", "completed", "done"})


def eligible(project, workspace):
    return (visible_project(project, workspace) and project.get("lead_type") == "agent"
            and project.get("lead_id"))


def open_card(card):
    if card.get("duplicate_of") or card["status_category"] not in CATEGORIES:
        return False
    # A stage barrier blocks producing the next episode. An already delegated
    # independent return can still need acknowledgement on the original card.
    blockers = [r for r in card.get("blocked_by") or [] if r["closed"] is False]
    return (card["blocked_count"] == len(blockers) and all(r["via"] == "stage" for r in blockers))


def receipt(card, lead, user, runs, comments, since, now):
    """A checklist can identify unfinished work. It cannot authorize that work."""
    desc = card.get("description") or ""
    ready = []
    if START in desc or END in desc:
        _, owner, review, items = parse(desc)
        view = evaluate(owner, review, items)
        ready = [i for i in view["items"] if i["status"] in {"待接", "待办", "在办"}
                 and not i["unmet_dependencies"]]
        if not ready:
            return None
    gap = find_signal(card, lead, runs, comments, since, now, grace=0)
    if gap or not comments or card.get("blocked_count"):
        return gap
    # A trusted supplement on a ready card, without a subsequent pickup.
    # A plain archived note, a checklist alone or an arbitrary member cannot trigger a Run.
    post = max(comments, key=lambda x: (_time(x["created_at"]), x["id"]))
    at = _time(post["created_at"])
    if (not since <= at <= now or post.get("revision") != 1 or post.get("type") != "comment"
            or post.get("resolved_at") or post.get("deleted_at")
            or not (post.get("content") or "").strip() or post.get("content_truncated")):
        return None
    if post["author_type"] == "member":
        if post["author_id"] != user or post.get("source_task_id"):
            return None
        addressed = _mentions(post) == {lead}
        if addressed and not post["content"].lstrip().startswith("/note"):
            relevant = [r for r in runs if r["agent_id"] == lead and (
                r.get("trigger_comment_id") == post["id"] or post["id"] in
                (r.get("delivered_comment_ids") or []) + (r.get("supplement_comment_ids") or []))]
            if relevant and all(r["status"] in {"failed", "timed_out"} for r in relevant):
                last = max(_time(r["completed_at"]) for r in relevant)
                if not any(_time(r["created_at"]) >= at and r not in relevant for r in runs):
                    return dict(kind="failed_pickup", source_id=post["id"], source_run_id=None,
                                at=last.isoformat(), key="failed-pickup:" + post["id"])
    elif post["author_type"] == "agent" and post["author_id"] == lead:
        if not any(r["id"] == post.get("source_task_id") and r["agent_id"] == lead
                   and r["status"] == "completed" and _time(r["started_at"]) <= at <= _time(r["completed_at"])
                   for r in runs):
            return None
    else:
        return None
    attachments = [f for f in post.get("attachments") or []
               if f.get("issue_id") == card["id"] and f.get("workspace_id") == card["workspace_id"]
               and f.get("comment_id") == post["id"] and f.get("uploader_id") == post["author_id"]
               and f.get("uploader_type") == post["author_type"] and f.get("size_bytes", 0) > 0
               and _id(f["id"], "attachment")]
    first = post["content"].strip().splitlines()[0].strip()
    bound = [item for item in ready
             if first == "/note continuation-return.v1 " + item["id"]
             or (item["status"] in {"待接", "待办"} and any(
                 ref in item["evidence"] for ref in [post["id"], *(f["id"] for f in attachments)]))]
    if not attachments or len(bound) != 1:
        return None
    for run in runs:
        if run["id"] == post.get("source_task_id"):
            continue
        if (_time(run["created_at"]) >= at or post["id"] == run.get("trigger_comment_id")
                or post["id"] in (run.get("delivered_comment_ids") or [])
                or post["id"] in (run.get("supplement_comment_ids") or [])):
            return None
    return dict(kind="ready_material", source_id=post["id"], source_run_id=post.get("source_task_id"),
                at=at.isoformat(), key="ready-material:" + bound[0]["item_sha256"])


def _rules(get, card):
    rules = get("/api/issues/" + card["id"] + "/wakeups")
    require(isinstance(rules, list) and all(
        w["issue_id"] == card["id"] and w["workspace_id"] == card["workspace_id"]
        and type(w["enabled"]) is bool for w in rules))
    return rules


def inspect(get, card, lead, user, since, now, next_since=None, failure_since=None):
    issue = _id(card["id"], "issue")
    base = "/api/issues/" + issue
    runs = get(base + "/task-runs?scope=issue&view=timeline", ("X-Active-Runs-Truncated",))
    require(isinstance(runs, list))
    for r in runs:
        require(r["issue_id"] == issue and r["workspace_id"] == card["workspace_id"]
                and r.get("project_id", card["project_id"]) == card["project_id"]
                and not r.get("restricted") and r["status"] in ACTIVE | TERMINAL)
        _id(r["id"], "run")
        _id(r["agent_id"], "agent")
    if any(r["status"] in ACTIVE for r in runs):
        return "busy", None
    comments = get(base + "/comments", _INCOMPLETE_COMMENTS)
    require(isinstance(comments, list) and all(c["issue_id"] == issue and _id(c["id"], "comment")
            and not c.get("restricted") for c in comments))
    require(len({c["id"] for c in comments}) == len(comments)
            and len({r["id"] for r in runs}) == len(runs))
    signal = receipt(card, lead, user, runs, comments, since, now)
    if not signal and (next_since or failure_since) and START in (card.get("description") or ""):
        _, owner, review, items = parse(card["description"])
        rows = evaluate(owner, review, items)["items"]
        if next_since:
            signal = continuation.candidate(card, lead, user, runs, comments, rows, next_since, now)
        elif failure_since:
            signal = continuation.failure(card, lead, runs, comments, rows, failure_since, now)
        if signal:
            signal, due = continuation.scheduled(signal, _rules(get, card), runs, lead,
                                                 now, GRACE, outstanding_wakeup)
            if due:
                return "covered", due
    if not signal:
        return "quiet", None
    if now - _time(signal["at"]) < GRACE:
        return "grace", None
    return "candidate", signal


def outstanding_wakeup(rule):
    if rule["enabled"] or rule.get("last_task_status") in ACTIVE:
        return True
    # On registration against an already terminal Run, Multica consumes a
    # once subscription before dispatch. Its next Run is still unassigned.
    # The API can redact the source filter, so hold even without that ID.
    return (rule.get("kind") == "event" and rule.get("mode") == "once"
            and not _RUN_END_EVENTS.isdisjoint(rule.get("event_types") or ())
            and rule.get("fire_count") == 0 and not rule.get("last_task_id")
            and not any(rule.get(field) for field in ("disabled_at", "timed_out_at", "paused_reason")))


class Pickup(NativeSource):
    """Use the original authority, POST, readback and ledger. Recheck the gap before POST."""

    def __init__(self, registration, db_path, **options):
        super().__init__(registration, **options)
        self._db_path = db_path

    def _reservation(self, action, marker):
        require(isinstance(marker, str) and _MARKER.fullmatch(marker), "invalid_reminder_marker")
        return gate(self._db_path, action, self._workspace, self._project, self._issue,
                    marker.removeprefix("unblock.v1:"), "tencent")

    def _instruction(self, marker, *, coordinator=None):
        header = json.dumps(dict(self._scope, coordinator_id=coordinator or self._coordinator,
                                 marker=marker, issuer=self._user_id, type="pickup-review.v1"),
                            separators=(",", ":"), sort_keys=True)
        return header + "\n原卡有新回件或就绪材料，可能漏接。请按 workspace-coordination 在原卡核原件、权限、分工、暂停、在途及已办。仅核接手，不授权制作、重录、付费或代签。确认缺手且在既有授权内才由唯一派发者补一次具名交接，核真实承接；若你自己主责就直接核收，不自我派发。已有交接、真等待、确认不全或投递未知仅核账。"

    def _current_send_view(self):
        require(self._enabled and self._appointment is not None and self.guard(), "pickup_stopped")
        card = self._bind()
        project = self._get("/api/projects/" + self._project, dict)
        require(eligible(project, self._workspace) and project["id"] == self._project
                and project["lead_id"] == self.lead and card["revision"] == self.revision
                and open_card(card), "pickup_changed")
        lead = self._get("/api/agents/" + self.lead, dict)
        require(lead["workspace_id"] == self._workspace and lead["id"] == self.lead
                and lead["archived_at"] is None, "lead_unconfirmed")
        status, found = inspect(lambda path, headers=(): self._request(
            "GET", path, incomplete_headers=headers), card, self.lead, self._user_id,
            self.since, datetime.now(timezone.utc), getattr(self, "next_since", None),
            getattr(self, "failure_since", None))
        require(status == "candidate" and found == self.signal, "pickup_changed")
        rules = self._wakeup_rows()
        require(not any(outstanding_wakeup(rule) for rule in rules), "wakeup_exists")
        previous = [rule["last_task_id"] for rule in rules
                    if rule["parent_comment_id"] == self._thread and rule.get("last_task_id")
                    and _CLOUD_MARKER.fullmatch(rule["instruction"].partition("\n")[0])]
        if previous:
            runs = self._issue_runs()
            # Start is checked on the Run, including when Multica merged a
            # wakeup into an ordinary Run. Missing history cannot prove absence.
            require(all(run_id in runs and runs[run_id].get("started_at") is None
                        for run_id in previous), "wakeup_exists")
        return card, rules

    def _recheck_appointment(self):
        super()._recheck_appointment()
        if not self.guard():
            raise NotificationNotSent("pickup_stopped")

    def _delivery(self, marker, rule):
        if rule is not None:
            # Matching was exact. The reservation protects registration. Our
            # original ledger remains pending until a Run really starts.
            self._reservation("complete", marker)
        return super()._delivery(marker, rule)

    def send(self, marker):
        reservation = self._reservation("claim", marker)
        if reservation == "busy":
            raise NotificationNotSent("wakeup_gate_busy")
        if reservation != "won":
            return None  # The ledger will look up the existing attempt by marker.
        try:
            return self.notify(marker)
        except (NativeSourceError, NativeHTTPError, NotificationNotSent) as exc:
            # NativeSource records the attempt before entering the POST. A
            # failure once it has done so must keep the durable reservation.
            if self._poll_basis[1]["checkpoint_id"] in self._attempted:
                raise
            if self._reservation("abort", marker) != "released":
                raise NativeSourceError("wakeup_gate_release_unconfirmed") from None
            if isinstance(exc, NotificationNotSent):
                raise
            raise NotificationNotSent(exc.code) from None


class ContinuationPickup(Pickup):
    def _instruction(self, marker, *, coordinator=None):
        header = dict(self._scope, coordinator_id=coordinator or self._coordinator,
                      marker=marker, issuer=self._user_id, type="continuation-review.v1")
        return json.dumps(header, separators=(",", ":"), sort_keys=True) + (
            "\n原卡可能缺下一步。仅请现任协调员核原帖、直接子件、委托与停点、原请示、"
            "回件、实办和复查安排。已覆盖、有效等待、暂停、拒绝或情况不明只核账。"
            "确认漏接才交原主责补一次，核到接回；本人主责不自派。受管事项由唯一写者处理。"
            "提醒不授予执行或审批权，不代发请示、不启动生产、不改权限。")


class FailedAssignmentPickup(ContinuationPickup):
    """Native direct assignments can fail before the worker posts a comment."""
    issue_level = True


def _ownership_subject(project, card, user, since):
    """Identify only explicit gaps. Free-form instructions need human review."""
    if (not open_card(card) or card["blocked_count"] or card.get("parent_issue_id")
            or card.get("archived_at") or card.get("deleted_at") or card.get("restricted")
            or card.get("metadata") or card.get("properties") or card.get("requester_id")
            or "parent_issue_id" not in card or card.get("creator_type") != "member"
            or card.get("creator_id") != user):
        return None
    if project["lead_type"] is None and project["lead_id"] is None:
        return "project:" + project["id"]
    if project["lead_type"] not in ("agent", "member") or not project["lead_id"]:
        return None
    if (card["assignee_type"] is None and card["assignee_id"] is None
            and _time(card["created_at"]) >= since and card["status_category"] in ("todo", "in_progress")
            and not (card["description"] or "").strip()):
        return "issue:" + card["id"]
    return None


class OwnershipPickup(Pickup):
    """An Issue-level responsibility check. There is no originating comment."""

    issue_level = True

    def _instruction(self, marker, *, coordinator=None):
        header = dict(self._scope, coordinator_id=coordinator or self._coordinator,
                      marker=marker, issuer=self._user_id, type="ownership-review.v1")
        return json.dumps(header, separators=(",", ":"), sort_keys=True) + (
            "\n请现任协调员仅查本卡及项目的主责。先查任命、原卡和已办，成员主责有效。"
            "项目缺任命按项目合并一次，交有权人处理。已有主责请其接回，确认缺手才按原授权"
            "交接一次，记录依据、接回人和复查点。投递未知只对账，不自唤醒，不改权限、"
            "不激活暂停工作，不代办生产、付费或签认。")

    def _current_send_view(self):
        require(self._enabled and self._appointment and self.guard(), "pickup_stopped")
        card = self._bind()
        project = self._get("/api/projects/" + self._project, dict)
        require(visible_project(project, self._workspace) and project["id"] == self._project
                and card["revision"] == self.revision
                and (project["lead_type"], project["lead_id"]) == self.lead
                and _ownership_subject(project, card, self._user_id, self.since) == self.subject,
                "ownership_changed")
        with closing(sqlite3.connect(Path(self._db_path).absolute().as_uri() + "?mode=ro", uri=True)) as db:
            require(db.execute("SELECT 1 FROM unblock_owner_watch WHERE workspace=? AND subject=? "
                               "AND opened=?", (self._workspace, self.subject, self.opened)).fetchone(),
                    "ownership_epoch_changed")
        # No past or concurrent handoff on this anchor. Never mine comments
        # for instructions, invent a parent, or retry a historical wakeup.
        require(not self._issue_runs(), "ownership_history")
        require(not self._get(self._issue_path + "/comments", list, incomplete_headers=_INCOMPLETE_COMMENTS),
                "ownership_history")
        rules = self._wakeup_rows()
        require(not rules, "wakeup_exists")
        return card, rules


def pages(get, resource, **filters):
    seen = set()
    total = None
    while True:
        path = "/api/" + resource + "?" + urlencode(dict(filters, limit=100, offset=len(seen)), safe=",")
        page = get(path)
        if total is None:
            total = page["total"]
        require(page["total"] == total and isinstance(page[resource], list))
        for row in page[resource]:
            key = _id(row["id"], resource)
            require(key not in seen)
            seen.add(key)
            yield row
        if len(seen) == total:
            break
        require(page[resource] and len(seen) < total)


def _recover(db, path, base, report):
    keys = db.execute("SELECT scope_key,checkpoint_id FROM unblock_notifications "
                      "WHERE receipt_json IS NULL AND (checkpoint_id LIKE 'pickup:%' "
                      "OR checkpoint_id LIKE 'ownership:%' OR checkpoint_id LIKE 'continuation:%')").fetchall()
    for scope, key in keys:
        instance, workspace, project, issue, post = json.loads(scope)
        if (instance, workspace) != (base["instance_id"], base["workspace_id"]):
            continue
        receiver = {"ownership": OwnershipPickup, "continuation": ContinuationPickup if post else FailedAssignmentPickup,
                    "pickup": Pickup}[key.partition(":")[0]]
        source = receiver(dict(base, project_id=project, issue_id=issue, thread_id=post), path,
                          recovery_only=True)
        result = reconcile_existing(path, scope, key, source.lookup)
        report["checks"].append(dict(issue=issue, source=post, **result))


def _ownership_episode(db, ws, subject, now):
    """A vacancy lasts across edits and releases until a real assignment appears."""
    with db:
        db.execute("""INSERT OR IGNORE INTO unblock_owner_watch
                   (workspace, subject, opened, due) VALUES (?,?,?,?)""",
                   (ws, subject, now.isoformat(), (now + GRACE).isoformat()))
        return db.execute("SELECT opened,due,cursor FROM unblock_owner_watch WHERE workspace=? AND subject=?",
                          (ws, subject)).fetchone()


def _check_ownership(db, path, base, projects, cards, excluded, get, report, since, now, write, guard):
    """Use the same two directory pages. Only expand a due, unresolved vacancy."""
    ws = base["workspace_id"]
    if write:
        db.execute("""CREATE TABLE IF NOT EXISTS unblock_owner_watch (
            workspace TEXT, subject TEXT, opened TEXT NOT NULL, due TEXT NOT NULL,
            cursor INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(workspace,subject))""")
        # A filtered-out project, a move or an incomplete read is not a recovery.
        restored = ["project:" + pid for pid, p in projects.items()
                    if p.get("lead_type") in {"member", "agent"} and p.get("lead_id")]
        restored.extend("issue:" + c["id"] for c in cards if c.get("workspace_id") == ws
                        and c.get("assignee_type") in {"member", "agent", "squad"} and c.get("assignee_id"))
        with db:
            db.executemany("DELETE FROM unblock_owner_watch WHERE workspace=? AND subject=?",
                           ((ws, key) for key in restored))

    groups = {}
    review = report["ownership"] = []
    for card in cards:
        issue = card["id"]
        if issue in excluded or card.get("workspace_id") != ws or card.get("duplicate_of"):
            continue
        project = projects.get(card.get("project_id"))
        if not project:
            if "project_id" in card and card["project_id"] is None:
                review.append(dict(issue=issue, status="no_project"))
            continue
        try:
            subject = _ownership_subject(project, card, base["expected_user_id"], since)
            if subject:
                groups.setdefault(subject, []).append(card)
            elif not project.get("lead_id") or not card.get("assignee_id"):
                review.append(dict(issue=issue, status="manual_review"))
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            report["unknown"].append([issue, type(exc).__name__])

    # The existing delivery loop runs first. Keep the extra read load bounded
    # even when a large project loses its appointment or is being imported.
    remaining = 8
    for subject, choices in sorted(groups.items()):
        row = dict(subject=subject, count=len(choices), status="preview")
        review.append(row)
        try:
            if not write:
                continue
            episode = _ownership_episode(db, ws, subject, now)
            if not episode:
                row["status"] = "changed"
                continue
            opened, due, cursor = episode
            if now < _time(due):
                row.update(status="waiting", due=due)
                continue
            tag = "ownership:" + hashlib.sha256(json.dumps(
                [base["instance_id"], ws, subject, opened]).encode()).hexdigest()
            claim = db.execute("SELECT receipt_json FROM unblock_notifications WHERE checkpoint_id=?",
                               (tag,)).fetchone()
            if claim:
                row["status"] = "verify_handoff" if claim[0] else "unknown_delivery"
            else:
                row["status"] = "manual_review"
                ordered = sorted(choices, key=lambda c: c["id"])
                # Skip previously examined, ineligible anchors on a later pass.
                start = cursor % len(ordered)
                for card in (ordered[start:] + ordered[:start])[:2]:
                    if not remaining:
                        row.update(status="deferred", reason="inspection_budget")
                        break
                    remaining -= 1
                    cursor += 1
                    issue, pid = card["id"], card["project_id"]
                    root = "/api/issues/" + issue
                    if (get(root + "/task-runs?scope=issue&view=timeline", ("X-Active-Runs-Truncated",))
                            or get(root + "/comments", _INCOMPLETE_COMMENTS)
                            or get(root + "/wakeups")):
                        continue
                    row.update(issue=issue, status="deferred")
                    binding = read_appointment(base["appointment_ssh_config"], base["instance_id"], ws)
                    reg = dict(base, project_id=pid, issue_id=issue, notifications_enabled=True, roles={})
                    source = OwnershipPickup(bind_appointment(reg, binding), path,
                                             appointment_reader=read_appointment)
                    source.subject, source.since, source.guard = subject, since, guard
                    source.opened = opened
                    source.revision = card["revision"]
                    source.lead = (projects[pid]["lead_type"], projects[pid]["lead_id"])
                    source._poll_basis = (None, {"checkpoint_id": tag})
                    hold = source.check_ready()
                    if hold:
                        row["reason"] = hold
                        break
                    scope = json.dumps([base["instance_id"], ws, pid, issue, None], separators=(",", ":"))
                    row.update(reconcile(path, scope, tag, source.send, source.lookup))
                    break
            # The receipt only confirms delivery. Recheck responsibility even
            # without an activity change. Never re-send to escalate an open case.
            if row.get("reason") != "inspection_budget":
                delay = GRACE if row["status"] == "deferred" or cursor < len(choices) else timedelta(minutes=15)
                next_check = (now + delay).isoformat()
                with db:
                    db.execute("""UPDATE unblock_owner_watch SET due=?, cursor=?
                               WHERE workspace=? AND subject=? AND opened=? AND due=?""",
                               (next_check, cursor, ws, subject, opened, due))
                row["due"] = next_check
        except (NativeHTTPError, ValueError, KeyError, TypeError, OSError, AttributeError, sqlite3.Error) as exc:
            report["unknown"].append([subject, type(exc).__name__])


def sweep(settings, registered, db_path, now, *, applying=True, guard=lambda: True,
          connections=None, release=None):
    mode = settings["mode"]
    since = _time(settings["since"])
    next_since = _time(settings["continuation_since"]) if settings.get("continuation_since") else None
    require(next_since is None or since <= next_since <= now, "invalid_continuation_since")
    failure_since = _time(settings["failure_since"]) if settings.get("failure_since") else None
    require(failure_since is None or since <= failure_since <= now, "invalid_failure_since")
    ws = _id(settings["workspace_id"], "workspace")
    require(mode in {"active", "observe", "drain"} and since <= now)
    bindings = registered if connections is None else connections
    configs = [{k: r[k] for k in FIELDS if k in r} for r in bindings
               if r["instance_id"] == settings["instance_id"] and r["workspace_id"] == ws]
    require(configs and all(c == configs[0] for c in configs), "operator_binding_conflict")
    base = configs[0]
    excluded = {r["issue_id"] for r in registered}
    http = NativeHTTP(origin=base["origin"], token=os.environ["MULTICA_UNBLOCK_ACCESS_TOKEN"],
                      allow_private_http=base.get("allow_private_http", False))
    requests = 0

    def get(path, headers=()):
        nonlocal requests
        requests += 1
        return http.request("GET", path, workspace_id=None if path == "/api/me" else ws,
                            incomplete_headers=headers)

    require(get("/api/me")["id"] == base["expected_user_id"], "identity_mismatch")
    report = dict(mode=mode, projects=0, open=0, inspected=0, busy=0, grace=0, checks=[], unknown=[])
    write = applying and mode == "active"
    with closing(sqlite3.connect(Path(db_path).absolute().as_uri() + "?mode=" +
                                 ("rw" if applying else "ro"), uri=True)) as db:
        db.execute("SELECT marker FROM unblock_notifications LIMIT 0")
        if applying:
            _recover(db, db_path, base, report)
        if mode == "drain":
            return report
        if write:
            if next_since or failure_since:
                db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS unblock_continuation_once
                    ON unblock_notifications(checkpoint_id) WHERE checkpoint_id GLOB 'continuation:*'""")
            if settings.get("ownership_since"):
                db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS unblock_owner_once
                    ON unblock_notifications(checkpoint_id) WHERE checkpoint_id GLOB 'ownership:*'""")
            db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS unblock_pickup_once
                ON unblock_notifications(checkpoint_id) WHERE checkpoint_id GLOB 'pickup:*'""")
            db.execute("""CREATE TABLE IF NOT EXISTS unblock_pickup_seen (
                workspace TEXT, issue TEXT, fingerprint TEXT NOT NULL, PRIMARY KEY(workspace, issue))""")
        directory = {p["id"]: p for p in pages(get, "projects") if visible_project(p, ws)}
        projects = {pid: p for pid, p in directory.items() if eligible(p, ws)}
        report["projects"] = len(projects)
        statuses = get("/api/issue-statuses")["statuses"]
        require(statuses and all(s["workspace_id"] == ws for s in statuses))
        keys = [s["key"] for s in statuses if s["category"] in CATEGORIES]
        require(keys)
        cards = list(pages(get, "issues", status=",".join(keys)))
        for card in cards:
            issue = card["id"]
            try:
                require(card["workspace_id"] == ws)
                project = projects.get(card.get("project_id"))
                if not project or issue in excluded or not open_card(card):
                    continue
                report["open"] += 1
                lead = _id(project["lead_id"], "lead")
                at = _time(card.get("last_activity_at") or card["updated_at"])
                if at < since:
                    continue
                follow = next_since if next_since and at >= next_since and continuation.eligible(card, lead) else None
                worker = card.get("assignee_id")
                failure = failure_since if (failure_since and at >= failure_since and worker
                                             and worker != lead and continuation.eligible(card, worker)) else None
                if now - at < GRACE and not (follow or failure):
                    report["grace"] += 1
                    continue
                fingerprint = json.dumps([release, settings["since"], settings.get("continuation_since"), project["id"], lead,
                                          card["revision"], at.isoformat(), settings.get("failure_since")])
                if write:
                    seen = db.execute("SELECT fingerprint FROM unblock_pickup_seen WHERE workspace=? "
                                      "AND issue=?", (ws, issue)).fetchone()
                    if seen:
                        cached, _, retry = seen[0].rpartition("|")
                        if seen[0] == fingerprint or cached == fingerprint and now < _time(retry):
                            continue
                report["inspected"] += 1
                state, signal = inspect(get, card, lead, base["expected_user_id"], since, now, follow, failure)
                if state in {"grace", "busy"}:
                    report[state] += 1
                    continue
                if state == "covered":
                    report.setdefault("covered", []).append(dict(issue=issue, revisit=signal.isoformat()))
                    fingerprint += "|" + signal.isoformat()
                    signal = None
                if signal:
                    identity = [base["instance_id"], ws, project["id"], issue, signal["key"]]
                    followup = signal["key"].startswith("next:")
                    if not followup and now - at < GRACE:
                        report["grace"] += 1
                        continue
                    prefix = "continuation:" if followup else "pickup:"
                    tag = prefix + hashlib.sha256(json.dumps(identity).encode()).hexdigest()
                    reg = dict(base, issue_id=issue, thread_id=signal["source_id"], project_id=project["id"],
                               notifications_enabled=True, roles={})
                    scope = scope_key(reg) if signal["source_id"] else json.dumps(
                        [base["instance_id"], ws, project["id"], issue, None], separators=(",", ":"))
                    row = dict(issue=issue, source=signal["source_id"], kind=signal["kind"], status="preview")
                    if signal["kind"] == "execution_unconfirmed":
                        row["source_run"] = signal["source_run_id"]
                    report["checks"].append(row)
                    if not write:
                        continue
                    prior = db.execute("SELECT 1 FROM unblock_notifications WHERE checkpoint_id=?",
                                       (tag,)).fetchone()
                    if not prior:
                        rules = _rules(get, card)
                        if any(outstanding_wakeup(rule) for rule in rules):
                            row.update(status="deferred", reason="wakeup_exists")
                            continue
                        binding = read_appointment(base["appointment_ssh_config"], base["instance_id"], ws)
                        receiver = ContinuationPickup if followup else Pickup
                        if signal["source_id"] is None:
                            receiver = FailedAssignmentPickup
                        source = receiver(bind_appointment(reg, binding), db_path, appointment_reader=read_appointment)
                        source.next_since = follow if followup else None
                        source.failure_since = failure if followup else None
                        source.lead, source.revision = lead, card["revision"]
                        source.signal, source.since, source.guard = signal, since, guard
                        source._poll_basis = (None, {"checkpoint_id": tag})
                        hold = source.check_ready()
                        if hold:
                            row.update(status="deferred", reason=hold)
                            continue
                        row.update(reconcile(db_path, scope, tag, source.send, source.lookup))
                        if row["status"] == "deferred":
                            continue
                    else:
                        row.update(status="claimed")
                if write:
                    with db:
                        db.execute("INSERT OR REPLACE INTO unblock_pickup_seen VALUES(?,?,?)",
                                   (ws, issue, fingerprint))
            except (NativeHTTPError, ValueError, KeyError, TypeError, OSError, AttributeError, sqlite3.Error) as exc:
                report["unknown"].append([issue, type(exc).__name__])
        # Keep ownership discovery separate from receipt eligibility and its activity cache.
        if settings.get("ownership_since"):
            _check_ownership(db, db_path, base, directory, cards, excluded, get, report,
                             _time(settings["ownership_since"]), now, write, guard)
    report["discovery_reads"] = requests
    return report
