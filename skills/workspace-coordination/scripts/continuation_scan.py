"""Read-only pre-exit and idle review. Signals are never permission to dispatch."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parent))
from issue_checklist import parse, evaluate, visible_lines, START, END


IN_FLIGHT = {"queued", "deferred", "dispatched", "running", "waiting_local_directory"}
TERMINAL_RUNS = {"completed", "cancelled", "failed", "canceled", "timed_out", "stopped"}
INACTIVE_CARDS = {"done", "closed", "cancelled", "canceled", "paused"}
ISSUE_FIELDS = "id,workspace_id,project_id,identifier,revision,status,status_category,assignee_type,assignee_id,blocked_count,description"
DIRECT_MENTION = re.compile(r"^ {0,3}\[@[^\]\n]+\]\(mention://agent/([0-9a-f-]{36})\)(?=\s|$|[，。；：])")
INCOMPLETE = re.compile(r"truncat|next (?:thread|reply) cursor|incomplete", re.I)
WAIT_HOURS = {"production": 1, "downstream": 4, "ordinary": 12, "observation": 24}
EXTERNAL = re.compile(r"external-wait\.v1 (\S+)")


def require(condition):
    if not condition:
        raise ValueError("incomplete or inconsistent native records")


def native_task_id(env):
    """A warm session rotates the task ID per turn. Never export its environment."""
    direct = env.get("MULTICA_TASK_ID")
    if "MULTICA_TASK_ENV_FILE" not in env:
        return direct
    path = Path(env["MULTICA_TASK_ENV_FILE"])
    require(path.is_absolute() and not path.is_symlink() and path.is_file())
    overlay = json.loads(path.read_bytes())
    require(overlay.get("active") is True and isinstance(overlay.get("env"), dict))
    task = overlay["env"].get("MULTICA_TASK_ID")
    require(isinstance(task, str) and str(UUID(task)) == task and direct in (None, "", task))
    return task


def timestamp(s):
    # The CLI emits RFC3339Nano. Older Python accepts only milliseconds or microseconds.
    s = re.sub(r"\.(\d+)", lambda m: "." + m[1][:6].ljust(6, "0"), s, count=1)
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    require(dt.utcoffset() is not None)
    return dt


def checklist(description):
    if not description or (START not in description and END not in description):
        return {"checklist": "missing"}
    try:
        _, owner, review, items = parse(description)
        view = evaluate(owner, review, items)
    except ValueError:
        return {"checklist": "invalid"}
    # Waiting, deferred and blocked work must not become executable through a scan.
    result = {"checklist": "present", "ready": view["ready_item_ids"]}
    # Show the first unresolved steps and only their direct dependents.
    # Empty lists matter: a standalone handoff can stall without blocking a sibling.
    progress = {item["id"]: [] for item in view["items"]
                if item["status"] in ("在办", "等待", "待接") and not item["unmet_dependencies"]}
    for item in view["items"]:
        for dep in item["unmet_dependencies"]:
            if dep in progress:
                progress[dep].append(item["id"])
        if item["status"] in ("完成", "待办") and not item["unmet_dependencies"]:
            continue
        key = "blocked" if item["unmet_dependencies"] else {
            "待接": "handoff", "在办": "in_progress", "等待": "waiting", "后补": "deferred"
        }[item["status"]]
        result.setdefault(key, []).append(item["id"])
    if progress:
        result["verify_progress"] = progress
    return result


def related_runs(runs):
    linked = defaultdict(list)
    for run in runs:
        comment_ids = set(run.get("delivered_comment_ids") or []) | set(run.get("supplement_comment_ids") or [])
        if run.get("trigger_comment_id"):
            comment_ids.add(run["trigger_comment_id"])
        for comment_id in comment_ids:
            linked[comment_id].append(run)
    return linked


def briefly(runs, limit=4):
    return [[r["id"], r["agent_id"], r["status"]] for r in runs[-limit:]]


def run_progress(read, ws, project, issue, run_id, now):
    """Read one authorized run on demand. Never return tool arguments, output or a retry decision."""
    card = read("issue", "get", issue, "--fields", "id,workspace_id,project_id")
    require(card["id"] == issue and card["workspace_id"] == ws and card["project_id"] == project
            and not card.get("restricted"))

    def snapshot():
        runs = read("issue", "runs", issue)
        require(isinstance(runs, list))
        run, = [r for r in runs if r["id"] == run_id]
        require(all(r["workspace_id"] == ws and r["issue_id"] == issue and not r.get("restricted")
                    and r.get("project_id", project) == project and r["status"] in IN_FLIGHT | TERMINAL_RUNS
                    for r in runs))
        peers = [r for r in runs if r["agent_id"] == run["agent_id"] and r["id"] != run_id]
        return run, peers

    run, _ = snapshot()
    messages = read("issue", "run-messages", run_id)
    require(isinstance(messages, list))
    calls = set()
    last = run.get("started_at") or run["created_at"]
    for seq, m in enumerate(sorted(messages, key=lambda x: x["seq"]), 1):
        require(m["task_id"] == run_id and m["issue_id"] == issue and not m.get("restricted")
                and m["seq"] == seq and not m.get("output_truncated"))
        if timestamp(m["created_at"]) > timestamp(last):
            last = m["created_at"]
        if m["type"] in ("tool_use", "tool_result"):
            key = m["call_id"]
            require(isinstance(key, str) and key)
            if m["type"] == "tool_use":
                require(key not in calls)
                calls.add(key)
            else:
                require(key in calls)
                calls.remove(key)
    fresh, others = snapshot()
    require(run == fresh)
    siblings = [r for r in others if run.get("wakeup_id") and r.get("wakeup_id") == run["wakeup_id"]]
    error = str(run.get("error") or "").lower()
    return dict(read_only=True, unknown=[], issue=issue, run=run_id, status=run["status"],
                attempt=run.get("attempt"), max_attempts=run.get("max_attempts"),
                model_capacity_reported="selected model is at capacity" in error,
                last_observed=last, seconds_since_event=max(0, int((now-timestamp(last)).total_seconds())),
                messages=len(messages), open_tool_calls=len(calls), same_wakeup=briefly(siblings),
                same_agent_in_flight=briefly([r for r in others if r["status"] in IN_FLIGHT]),
                delivered_context=run.get("delivered_comment_ids") or [],
                verify_supplements=run.get("supplement_comment_ids") or [])


def wakeup_state(row, now):
    state = row.get("last_task_status")
    if state in IN_FLIGHT:
        return "run_in_flight"
    if row.get("last_task_id") and state not in TERMINAL_RUNS:
        return "unconfirmed_run"
    if (row.get("timed_out_at") or row.get("expires_at") and timestamp(row["expires_at"]) <= now
            or row.get("max_fires") and row.get("fire_count", 0) >= row["max_fires"]
            or row.get("mode") == "once" and row.get("fire_count", 0) > 0):
        return "spent"
    if row.get("disabled_at") or row.get("paused_reason") or not row["enabled"]:
        return "disabled"
    if row.get("next_fire_at") and timestamp(row["next_fire_at"]) <= now:
        return "due"
    return "verify"


def release_check(request, rows, writer, candidate, deadline, now):
    """Locate evidence from the designated member. Never infer acceptance from text."""
    start = timestamp(request["created_at"])
    require(deadline >= start and not request.get("deleted_at"))
    require(re.fullmatch(r"[0-9a-fA-F]{8,64}", candidate))
    digest = re.compile(r"(?<![0-9a-f])" + candidate + r"[0-9a-f]{0," +
                        str(64 - len(candidate)) + r"}(?![0-9a-f])", re.I)
    # Older operations requests cite the delivery comment instead of copying its digest.
    cited = set(re.findall(r"#comment-([0-9a-f-]{36})(?![0-9a-f-])", request["content"]))
    require(digest.search(request["content"]) or any(
        row["id"] in cited and not row.get("deleted_at") and timestamp(row["created_at"]) <= start
        and digest.search(row["content"]) for row in rows))
    matches = []
    for row in rows:
        if (row["author_type"] != "member" or row["author_id"] != writer
                or row.get("deleted_at") or row["id"] == request["id"]
                or timestamp(row["created_at"]) < start):
            continue
        # A member session can leave a top-level /note citing the exact request.
        direct = row.get("parent_id") == request["id"]
        if not direct and not re.search(r"(?<![0-9a-f])" + re.escape(request["id"]) +
                                        r"(?![0-9a-f-])", row["content"], re.I):
            continue
        if digest.search(row["content"]):
            matches.append({"id": row["id"], "direct": direct,
                            "revision": row.get("revision"), "created_at": row["created_at"]})
    return {"writer_member": writer, "candidate": candidate, "check_at": deadline.isoformat(),
            "writer_comments": matches,
            "next_check": "verify_receipts" if matches else
                          "reconcile_missing_receipt" if now >= deadline else "wait"}


def external_check(source, owner, target, wakeups, states, now, inactive, tier=None):
    """Only reconcile native schedules. Never fetch or echo untrusted references."""
    expected = WAIT_HOURS[tier] * 3600 if tier else None
    marker = "external-wait.v1 " + target
    rows = []
    for rule in wakeups:
        if (rule.get("instruction") or "").partition("\n")[0].strip() != marker:
            continue
        state = states[rule["id"]]
        due = rule.get("next_fire_at")
        end = rule.get("expires_at")
        count = rule.get("fire_count", 0)
        limit = rule.get("max_fires")
        bound = (rule["kind"] == "at" and rule["mode"] == "once" and count == 0) or (
            rule["kind"] == "every" and rule["mode"] == "continuous"
            and type(limit) is int and 0 <= count < limit <= 4
            and (rule.get("interval_seconds") or 0) >= 900 and end)
        matches = rule.get("parent_comment_id") == source and rule.get("agent_id") == owner
        valid = bool(matches and bound and state == "verify" and due and not rule.get("last_error")
                     and timestamp(due) > now and (not end or timestamp(due) < timestamp(end)))
        interval = rule.get("interval_seconds") if rule["kind"] == "every" else None
        rows.append(dict(id=rule["id"], state=state, matches=matches, valid=valid,
                         interval_seconds=interval,
                         cadence_matches=interval == expected if expected and interval else None,
                         next_fire_at=due, expires_at=end, fire_count=count, max_fires=limit,
                         last_task_id=rule.get("last_task_id")))
    live = [r for r in rows if r["state"] not in ("spent", "disabled")]
    if inactive:
        status = "inactive_issue"
    elif len(live) == 1 and live[0]["valid"]:
        status = "scheduled"
    elif live:
        status = "reconcile"
    else:
        status = "history_only" if rows else "not_found"
    return dict(parent=source, owner=owner, status=status, rules=rows,
                tier=tier, expected_interval_seconds=expected)


def inspect(card, lead, runs, wakeups, comments, current=None, *,
            lead_type="agent", actor=None, source=None, now=None, release=None, external=None):
    issue, ws = card["id"], card["workspace_id"]
    for row in [*runs, *wakeups]:
        require(row["issue_id"] == issue and row["workspace_id"] == ws
                and row.get("project_id", card["project_id"]) == card["project_id"]
                and not row.get("restricted"))
    require(all(row["issue_id"] == issue and not row.get("restricted")
                and not row.get("content_truncated") and not row.get("thread_folded")
                for row in comments))
    require(all(isinstance(row["enabled"], bool) for row in wakeups))
    by_comment = {row["id"]: row for row in comments}
    by_run = {row["id"]: row for row in runs}
    require(len(by_comment) == len(comments) and len(by_run) == len(runs)
            and len({row["id"] for row in wakeups}) == len(wakeups))
    require(all(row.get("parent_id") is None or row["parent_id"] in by_comment for row in comments))
    summary = dict(issue=card["identifier"], id=issue, revision=card["revision"],
                   issue_state=card["status_category"],
                   **checklist(card.get("description")))
    summary["status_key"] = card.get("status", card["status_category"])
    summary["assignee_id"] = card.get("assignee_id")
    # A member discussion under a question is not its structured answer.
    questions = []
    for q in comments:
        if not q.get("question") or q.get("deleted_at") or q.get("resolved_at"):
            continue
        answer_id = q.get("question_answer_comment_id")
        answer = by_comment.get(answer_id)
        state = "open"
        if answer_id or q.get("question_answered_at"):
            state = "verify_answer" if (answer and not answer.get("deleted_at")
                and answer.get("parent_id") == q["id"] and answer.get("question_answer")
                and answer.get("author_type") == "member") else "unknown"
        questions.append(dict(id=q["id"], asker=q["author_id"], answer=answer_id, state=state))
    active = []
    for run in runs:
        require(isinstance(run["agent_id"], str) and bool(run["agent_id"]))
        if run["status"] in IN_FLIGHT:
            if run["id"] != current:
                active.append(run["id"])
        else:
            require(run["status"] in TERMINAL_RUNS)
    if current:
        current_run = by_run.get(current)
        require(current_run and current_run["status"] == "running"
                and current_run["agent_id"] == (actor or lead))
        received = set(current_run.get("delivered_comment_ids") or [])
        supplements = set(current_run.get("supplement_comment_ids") or [])
        trigger = current_run.get("trigger_comment_id")
        if trigger:
            received.add(trigger)
        require((received | supplements).issubset(by_comment))
        summary["current_run"] = {"id": current, "actor": current_run["agent_id"], "trigger": trigger,
                                  "project_lead": lead_type == "agent" and current_run["agent_id"] == lead,
                                  "received": sorted(received)[-4:]}
        if len(received) > 4:
            summary["current_run"]["earlier_received"] = len(received) - 4
        if supplements:
            summary["current_run"]["verify_supplements"] = sorted(supplements)
    if active:
        summary["in_flight"] = active
    inactive = card["status_category"] in INACTIVE_CARDS or bool(card.get("archived_at"))
    if inactive:
        summary["ready"] = []
        summary.pop("verify_progress", None)
        summary["hold"] = "inactive_issue"
    elif card.get("blocked_count") or summary["status_key"] in {"blocked", "backlog"}:
        # Keep progress visible to the owner. An empty checklist dependency set
        # does not clear an actual blocker or establish the status parking policy.
        summary["ready"] = []
        summary["hold"] = "verify_dependencies" if card.get("blocked_count") else "verify_status"
    now = now or datetime.now(timezone.utc)
    states = {r["id"]: wakeup_state(r, now) for r in wakeups}
    rules = [r["id"] for r in wakeups if states[r["id"]] not in ("spent", "disabled")]
    if rules:
        summary["verify_wakeups"] = rules
    # Keep the original branch and the receiver to separate delivery from actual take-up.
    rows = sorted(comments, key=lambda c: (timestamp(c["created_at"]), c["id"]))
    # Only explicit, standalone notes declare a wait. Links in ordinary conversation
    # (and quoted instructions from third parties) must never enroll a watch.
    waits = []
    for row in rows:
        if row["author_type"] != "agent" or row.get("deleted_at"):
            continue
        parts = row["content"].strip().split(maxsplit=1)
        if len(parts) == 2 and parts[0] == "/note":
            match = EXTERNAL.fullmatch(parts[1].splitlines()[0].strip())
            if match:
                waits.append(external_check(row["id"], row["author_id"], match[1], wakeups, states, now, inactive))
    if waits:
        summary["external_waits"] = waits
    runs = sorted(runs, key=lambda r: (timestamp(r["created_at"]), r["id"]))
    deliveries = related_runs(runs)
    owner_posts = [c for c in rows if c["author_type"] == lead_type and c["author_id"] == lead]
    if owner_posts:
        summary["last_owner_comment"] = owner_posts[-1]["id"]
    owner_ids = {c["id"] for c in owner_posts}
    outgoing = [c for c in rows if current and c.get("source_task_id") == current
                and c["author_id"] == summary["current_run"]["actor"] and c["author_type"] == "agent"]

    def reference(comment):
        cid = comment["id"]
        linked = deliveries[cid]
        sent_by = by_run.get(comment.get("source_task_id"))
        body = comment["content"].strip()
        ref = {
            "id": cid, "parent": comment.get("parent_id"),
            "note": body.split(maxsplit=1)[:1] == ["/note"],
            "owner_replies": [v["id"] for v in owner_posts if v.get("parent_id") == cid][-4:],
            "linked": [r["id"] for r in linked[-4:]],
            "delivery": briefly(linked),
            "source_run": sent_by["id"] if sent_by and comment["author_type"] == "agent"
                           and sent_by["agent_id"] == comment["author_id"] else None,
        }
        following = body.split(maxsplit=1)
        if ref["note"] and len(following) == 2 and following[1].splitlines()[0].strip() == "continuation-return.v1":
            ref["marked_return"] = True
        supplements = [r["id"] for r in linked if cid in (r.get("supplement_comment_ids") or [])]
        if supplements:
            ref["verify_supplements"] = supplements
        return ref

    # Keep the answer and its delivery evidence together, even when an
    # unrelated comment pushes the answer outside the recent returns.
    if questions:
        for q in questions:
            if q["state"] == "verify_answer":
                q["receipt"] = reference(by_comment[q["answer"]])
                q["respondent"] = by_comment[q["answer"]]["author_id"]
        summary["verify_questions"] = questions
    answered = {q["answer"] for q in questions if "receipt" in q}
    returns = [c for c in rows if c["id"] not in owner_ids and c["id"] not in answered]
    if returns:
        summary["check_returns"] = [reference(c) for c in returns[-4:]]
        if len(returns) > 4:
            summary["earlier_returns"] = len(returns) - 4
    if outgoing:
        handoffs = []
        for c in outgoing:
            ref = reference(c)
            if ref["note"]:
                continue
            targets = {m[1] for _, line in visible_lines(c["content"].splitlines())
                       if (m := DIRECT_MENTION.match(line))}
            if targets:
                handoffs.append({"id": c["id"], "parent": c.get("parent_id"),
                                 "mentioned_agents": sorted(targets), "delivery": ref["delivery"]})
        if handoffs:
            summary["outgoing_handoffs"] = handoffs[-4:]
            if len(handoffs) > 4:
                summary["earlier_handoffs"] = len(handoffs) - 4
    require(not (release or external) or source)
    if source:
        require(source in by_comment and not by_comment[source].get("deleted_at"))
        comment = by_comment[source]
        parent = comment.get("parent_id")
        branch = [c for c in rows if c.get("parent_id") == source]
        siblings = [c for c in rows if parent and c.get("parent_id") == parent and c["id"] != source]
        related = {source, *[c["id"] for c in branch], *[c["id"] for c in siblings]}
        if parent:
            related.add(parent)
        related_wakeups = [r for r in wakeups if r.get("parent_comment_id") in related]
        related_wakeups.sort(key=lambda r: (states[r["id"]] not in ("spent", "disabled"),
                                            timestamp(r["created_at"]) if r.get("created_at") else now,
                                            r["id"]))
        summary["source"] = {
            "author_type": comment["author_type"], "author_id": comment["author_id"],
            "revision": comment.get("revision"),
            "content_sha256": sha256(comment["content"].encode("utf-8")).hexdigest(),
            **reference(comment), "children": [reference(c) for c in branch[-4:]],
            "siblings": [reference(c) for c in siblings[-4:]],
            "earlier_related": max(0, len(branch) - 4) + max(0, len(siblings) - 4),
            "wakeups": [{"id": r["id"], "agent": r.get("agent_id"), "parent": r.get("parent_comment_id"),
                         "kind": r.get("kind"), "next_fire_at": r.get("next_fire_at"),
                         "state": states[r["id"]]}
                        for r in related_wakeups[-4:]],
        }
        if len(related_wakeups) > 4:
            summary["source"]["earlier_wakeups"] = len(related_wakeups) - 4
        if release:
            summary["source"]["release"] = release_check(comment, rows, *release, now)
        if external:
            summary["source"]["external_wait"] = external_check(
                source, external[0], external[1], wakeups, states, now, inactive,
                tier=external[2] if len(external) == 3 else None)
    if runs:
        newest = runs[-1]
        summary["latest_run"] = [newest["id"], newest["status"]]
    return summary


def scan(read, ws, project, issue=None, current=None, *, actor=None, source=None, release=None, external=None,
         require_lead=False):
    p = read("project", "get", project)
    require(p["id"] == project and p["workspace_id"] == ws and not p["archived_at"])
    lead = p.get("lead_id")
    require(not lead or p.get("lead_type") in ("agent", "member"))
    if require_lead:
        # Only a current identity check. Neither historical authority nor a use permit.
        require(issue and current and actor and p.get("lead_type") == "agent" and actor == lead)
    cards = []
    if issue:
        cards.append(issue)
    else:
        seen = set()
        total = None
        while True:
            page = read("issue", "list", "--project", project, "--limit", "100",
                        "--offset", str(len(seen)), "--sort", "created_at",
                        "--fields", "id,workspace_id,project_id,status_category")
            if total is None:
                total = page["total"]
            require(page["offset"] == len(seen) and page["total"] == total)
            for row in page["issues"]:
                require(row["workspace_id"] == ws and row["project_id"] == project
                        and row["id"] not in seen and row["status_category"])
                seen.add(row["id"])
                if row["status_category"] not in INACTIVE_CARDS:
                    cards.append(row["id"])
            if not page["has_more"]:
                require(len(seen) == total)
                break
            require(page["issues"] and len(seen) < total)
    result = {"read_only": True, "project": project, "lead": lead,
              "mode": "exit" if current else "inspect" if issue else "idle",
              "cards": [], "unknown": []}
    for cid in cards:
        try:
            c = read("issue", "get", cid, "--fields", ISSUE_FIELDS)
            require(c["id"] == cid and c["workspace_id"] == ws and c["project_id"] == project)
            comments = read("issue", "comment", "list", cid, "--full")
            rules = read("issue", "wakeup", "list", cid)
            runs = read("issue", "runs", cid)
            require(all(isinstance(x, list) for x in (comments, rules, runs)))
            if require_lead:
                latest = read("project", "get", project)
                require(latest["workspace_id"] == ws and latest["id"] == project and not latest["archived_at"]
                        and latest["lead_type"] == "agent" and latest["lead_id"] == actor
                        and not c.get("archived_at") and c["status_category"] not in INACTIVE_CARDS)
            result["cards"].append(inspect(c, lead, runs, rules, comments, current,
                                           lead_type=p.get("lead_type"), actor=actor, source=source,
                                           release=release, external=external))
        except (KeyError, AttributeError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
            result["unknown"].append([cid, type(exc).__name__])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace-id", type=UUID, required=True)
    parser.add_argument("--project", type=UUID, required=True)
    parser.add_argument("--issue", type=UUID)
    parser.add_argument("--current-run", type=UUID)
    parser.add_argument("--inspect-run", type=UUID, help="Read one Run's activity and queue without message bodies in the result")
    parser.add_argument("--require-project-lead", action="store_true",
                        help="Check this native Run against the current project lead. No approval or write.")
    parser.add_argument("--source-comment", type=UUID)
    parser.add_argument("--wait-tier", choices=WAIT_HOURS, help="Compare an existing interval without changing it")
    parser.add_argument("--wait-owner", type=UUID, help="Agent responsible for checking an external response")
    parser.add_argument("--external-ref", help="Exact public URL or non-sensitive reference used in the wakeup")
    parser.add_argument("--writer-member", type=UUID, help="Publishing member's native user UUID")
    parser.add_argument("--candidate", help="Release SHA-256 or a unique prefix of at least eight hex digits")
    parser.add_argument("--check-at", help="Agreed check time with UTC offset")
    args = parser.parse_args()
    if args.inspect_run and (not args.issue or args.current_run or args.source_comment or args.require_project_lead):
        parser.error("--inspect-run requires --issue and cannot be combined with an exit or source check")
    if args.current_run and not args.issue:
        parser.error("--current-run requires --issue")
    if args.source_comment and not args.issue:
        parser.error("--source-comment requires --issue")
    external = None
    if args.wait_tier or args.wait_owner or args.external_ref is not None:
        if not (args.source_comment and args.wait_owner and re.fullmatch(r"\S+", args.external_ref or "")):
            parser.error("external check requires --source-comment, --wait-owner and a single --external-ref")
        external = (str(args.wait_owner), args.external_ref, args.wait_tier)
    release = None
    if any(x is not None for x in (args.writer_member, args.candidate, args.check_at)):
        if not (args.source_comment and args.writer_member and args.check_at
                and re.fullmatch(r"[0-9a-fA-F]{8,64}", args.candidate or "")):
            parser.error("release check requires --source-comment, --writer-member, --candidate and --check-at")
        try:
            release = (str(args.writer_member), args.candidate, timestamp(args.check_at))
        except ValueError:
            parser.error("--check-at must be a timestamp with UTC offset")
    ws = str(args.workspace_id)

    def read(*parts):
        cli = os.getenv("MULTICA_CLI_PATH") or "multica"
        try:
            reply = subprocess.run([cli, "--workspace-id", ws, *parts, "--output", "json"],
                                   capture_output=True, encoding="utf-8", timeout=30, check=True)
        except subprocess.CalledProcessError as exc:
            if (parts[:2] == ("issue", "get") and parts[-2:] == ("--fields", ISSUE_FIELDS)
                    and "unknown flag: --fields" in (exc.stderr or "")):
                return read(*parts[:-2])
            raise
        require(not INCOMPLETE.search(reply.stderr))
        return json.loads(reply.stdout)
    try:
        current = args.current_run and str(args.current_run)
        actor = os.getenv("MULTICA_AGENT_ID") if current else None
        native_current = native_task_id(os.environ) if args.require_project_lead else os.getenv("MULTICA_TASK_ID")
        if args.require_project_lead:
            require(current and native_current == current and os.getenv("MULTICA_WORKSPACE_ID") == ws
                    and os.getenv("MULTICA_CLI_PATH") and actor)
        require(not current or not native_current or native_current == current)
        if actor:
            actor = str(UUID(actor))
        if args.inspect_run:
            result = run_progress(read, ws, str(args.project), str(args.issue), str(args.inspect_run),
                                  datetime.now(timezone.utc))
        else:
            result = scan(read, ws, str(args.project), args.issue and str(args.issue), current,
                          actor=actor, source=args.source_comment and str(args.source_comment),
                          release=release, external=external, require_lead=args.require_project_lead)
        if args.require_project_lead:
            require(native_task_id(os.environ) == current)
    except (KeyError, AttributeError, TypeError, ValueError, OSError, subprocess.SubprocessError) as exc:
        result = {"read_only": True, "unknown": [[str(args.project), type(exc).__name__]]}
    print(json.dumps(result, ensure_ascii=False))
    return 2 if result["unknown"] else 0


if __name__ == "__main__":
    sys.exit(main())
