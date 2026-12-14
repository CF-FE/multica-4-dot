"""Replay the historical CLOU-48 and P004 exports from local evidence."""

import argparse
import hashlib
import json
import re
from pathlib import Path
import sys
from uuid import UUID

SCRIPTS = Path(__file__).resolve().parents[2] / "skills/workspace-coordination/scripts"
sys.path.insert(0, str(SCRIPTS))
from preview_continuation import instant, preview_continuation, string


DECISION_TOOL = "mcp__decision-service-agent__get_decision"
FEEDBACK_TOOL = "mcp__decision-service-agent__record_decision_feedback"


def read(folder, name):
    path = folder / name
    try:
        return json.loads(path.read_bytes())
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def index_by(rows, key):
    index = {}
    for row in rows:
        value = row[key]
        check(value not in index, f"duplicate {key}: {value}")
        index[value] = row
    return index


def check(condition, message):
    if not condition:
        raise ValueError(message)


def at(row, field="created_at"):
    return instant(row[field], field)


def comment_ref(row):
    return "multica:comment:" + row["id"]


def run_ref(row):
    return "multica:run:" + row["id"]


def item(scope, handoff, owner, purpose, request, expected, version, origin, approval,
         sources, completion):
    target = dict(handoff_id=handoff, owner=owner, purpose=purpose, request=request,
                  expected_result=expected, version=version)
    binding = dict(scope=scope, target=target)
    return dict(id=expected, target=target, required_sources=sources, completion=completion,
                origin=dict(state="native", binding=binding, refs=[comment_ref(origin)],
                            observed_at=origin["created_at"]),
                authorization=dict(state="current", binding=binding, refs=[comment_ref(approval)],
                                   observed_at=approval["created_at"]),
                readback=[])


def observation(entry, source, state, observed_at, refs, *, complete=False, original_ref=None):
    evidence = dict(source=source, state=state, observed_at=observed_at, refs=refs, complete=complete,
                    binding=entry["origin"]["binding"])
    if original_ref:
        evidence["original_ref"] = original_ref
    entry["readback"].append(evidence)


def feedback_events(comment, issue_id):
    """Decode historical flat and event_json arguments without keeping write payloads."""
    events = {}
    for line in comment["content"].splitlines():
        if not line.lstrip().startswith("{"):
            continue
        event = json.loads(line)
        if "event_json" in event:
            event = json.loads(event["event_json"])
        if "event_id" not in event:
            continue
        event_id = event["event_id"]
        request, separator, kind = event_id.rpartition(".")
        check(separator and request and kind in {"application", "result"} and kind == event["kind"]
              and kind not in events and event["subject_ref"]["issue_id"] == issue_id
              and len(event["decision_ids"]) == 1 and str(event["revision"]) == "1",
              f"unexpected feedback binding in {comment_ref(comment)}")
        events[kind] = (event_id, request, event["decision_ids"][0], event["project_id"],
                        event["subject_ref"]["unit_id"])
    if events:
        check(set(events) == {"application", "result"} and events["application"][1:] == events["result"][1:],
              f"inconsistent feedback obligations in {comment_ref(comment)}")
    return events


def tool_body(message):
    # These logs append human-readable rendering after the first JSON value.
    # Even a truncated rendering may contain a complete leading JSON object.
    try:
        body, _ = json.JSONDecoder().raw_decode(message.get("output", "").lstrip())
    except (ValueError, AttributeError):
        return {}
    return body if isinstance(body, dict) else {}


def clou48(folder, scope, run_id, cut):
    runs = index_by(read(folder, "runs.json"), "id")
    run_id = str(UUID(string(run_id, "--run")))
    run = runs[run_id]
    issue = run["issue_id"]
    owner = run["agent_id"]
    check(run.get("started_at"), "selected Run did not start")
    cut = string(cut, "--cut")
    messages = index_by(read(folder, run_id + ".json"), "seq")
    if cut == "start":
        cutoff = run["started_at"]
        visible = []
    else:
        seq = int(cut)
        cutoff = messages[seq]["created_at"]
        visible = [messages[key] for key in sorted(messages) if key <= seq]
    horizon = instant(cutoff, "cutoff")
    check(horizon >= at(run, "started_at"), "cut precedes Run start")
    check(all(m["issue_id"] == issue and m["task_id"] == run_id and at(m) <= horizon for m in visible),
          "Run message identity or cutoff mismatch")
    notes = index_by(read(folder, "comments.json"), "id")
    mention = r"\]\(mention://agent/" + re.escape(owner) + r"\)"

    def eligible(note):
        return (note and note["issue_id"] == issue and note["author_type"] == "member"
                and at(note) <= horizon and at(note, "updated_at") <= horizon
                and re.search(mention, note["content"]))

    trigger = notes.get(run["trigger_comment_id"])
    if trigger:
        check(trigger["issue_id"] == issue and at(trigger) <= at(run, "started_at"),
              "original trigger is outside the selected Run")
    events = feedback_events(trigger, issue) if eligible(trigger) else {}
    unverified_trigger = trigger if not events else None
    if not events:
        candidates = []
        for previous in runs.values():
            if (previous["issue_id"], previous["workspace_id"], previous["agent_id"]) != (
                    issue, run["workspace_id"], owner) or at(previous) > horizon:
                continue
            note = notes.get(previous["trigger_comment_id"])
            if eligible(note) and (found := feedback_events(note, issue)):
                candidates.append((note, found))
        check(candidates, "feedback handoff missing from the trigger and visible same-card Runs")
        trigger, events = max(candidates, key=lambda pair: (at(pair[0]), pair[0]["id"]))
        check(all(found == events for _, found in candidates), "conflicting same-card feedback handoffs")

    _, request, decision, project, unit = events["application"]
    check(not scope.get("project_id") or scope["project_id"] == project, "CLOU-48 project mismatch")
    scope.update(workspace_id=run["workspace_id"], project_id=project, issue_id=issue)
    calls = {}
    responses = {}
    for message in visible:
        if message.get("tool") not in {DECISION_TOOL, FEEDBACK_TOOL}:
            continue
        call_id = message["call_id"]
        if message["type"] == "tool_use":
            check(call_id not in calls, f"duplicate call {call_id}")
            calls[call_id] = message
        elif message["type"] == "tool_result":
            check(call_id in calls and calls[call_id]["tool"] == message["tool"]
                  and call_id not in responses, f"unpaired result {call_id}")
            responses[call_id] = message
    latest_read = None
    submissions = {}
    for call_id, call in calls.items():
        params = call.get("input") or {}
        if call["tool"] == DECISION_TOOL and params.get("request_id") == request and call_id in responses:
            latest_read = responses[call_id]
        if call["tool"] == FEEDBACK_TOOL:
            payload = json.loads(params["event_json"]) if "event_json" in params else params
            event_id = payload.get("event_id")
            if (event_id in {event[0] for event in events.values()} and payload.get("project_id") == project
                    and payload.get("decision_ids") == [decision] and str(payload.get("revision")) == "1"
                    and payload.get("subject_ref", {}).get("issue_id") == issue
                    and payload.get("subject_ref", {}).get("unit_id") == unit):
                reply = responses.get(call_id)
                body = tool_body(reply) if reply else {}
                accepted = (body.get("received") is True and body.get("event_id") == event_id
                            and type(body.get("revision")) is int and body["revision"] == 1
                            and body.get("receipt_id"))
                prior = submissions.get(event_id)
                if accepted or not prior or not prior[2]:
                    submissions[event_id] = call, reply, accepted
    items = []
    for kind, (event_id, *_) in events.items():
        entry = item(scope, request, owner, "return_original_decision_feedback", request, event_id, "1",
                     trigger, trigger, ["decision_feedback"],
                     dict(action="handoff", owner=trigger["author_id"]))
        entry["origin"]["refs"].append(f"decision-service:decision:{decision}")
        if unverified_trigger:
            # Recover the old obligation while leaving this new instruction to its owner.
            entry["authorization"].update(state="unknown", refs=[comment_ref(unverified_trigger)],
                                          observed_at=unverified_trigger["created_at"])
        if latest_read:
            read_feedback(entry, latest_read, project, issue, unit, request, decision, kind)
        submission = submissions.get(event_id)
        if submission:
            call, reply, accepted = submission
            prior = entry["readback"][0] if entry["readback"] else {}
            ref = f"{run_ref(run)}:message:{(reply or call)['seq']}"
            if prior.get("state") == "confirmed" and accepted and prior["original_ref"] != accepted:
                observation(entry, "decision_feedback", "conflict", reply["created_at"], [ref])
            elif prior.get("state") not in {"confirmed", "conflict"} and (
                    accepted or not latest_read or (reply or call)["seq"] > latest_read["seq"]):
                entry["readback"].clear()
                refs = [*prior.get("refs", []), ref]
                if accepted:
                    observation(entry, "decision_feedback", "received", reply["created_at"], refs,
                                original_ref=accepted)
                elif not reply and (not run.get("completed_at") or at(run, "completed_at") > horizon):
                    observation(entry, "decision_feedback", "in_flight", call["created_at"], refs,
                                original_ref=f"{run_ref(run)}:call:{call['call_id']}")
                else:
                    observation(entry, "decision_feedback", "unknown", (reply or call)["created_at"], refs)
        items.append(entry)
    return cutoff, items


def read_feedback(entry, message, project, issue, unit, request, decision, kind):
    body = tool_body(message)
    refs = [f"multica:run:{message['task_id']}:message:{message['seq']}"]
    status = "unknown"
    complete = False
    receipt = None
    if "request_id" in body or "decision_id" in body:
        subject = body.get("subject_ref") or {}
        if (body.get("project_id"), body.get("request_id"), body.get("decision_id"),
                subject.get("issue_id"), subject.get("unit_id")) != (project, request, decision, issue, unit):
            status = "conflict"
        elif isinstance(body.get("feedback"), list):
            matches = [event for event in body["feedback"] if event.get("event_id") == entry["id"]]
            current = [event for event in matches if event.get("is_current") is True]
            coverage = body.get("coverage") or {}
            counts = coverage.get(kind) or {}
            expected = counts.get("expected" if kind == "application" else "expected_ended")
            received = counts.get("received")
            complete = (coverage.get("scope_complete") is True
                        and all(type(coverage.get(key)) is int and coverage[key] == 0
                                for key in ("unknown", "pending"))
                        and type(expected) is int and expected == 1
                        and type(received) is int and received == len(current))
            if len(current) == 1:
                record = current[0]
                subject = record.get("subject_ref") or {}
                if (record.get("project_id") == project and record.get("decision_ids") == [decision]
                        and record.get("kind") == kind and subject.get("issue_id") == issue
                        and subject.get("unit_id") == unit and type(record.get("revision")) is int
                        and record["revision"] == 1 and record.get("receipt_id")):
                    status = "confirmed"
                    receipt = record["receipt_id"]
                else:
                    status = "conflict"
            elif matches:
                status = "conflict"
            elif complete:
                status = "not_accepted"
    observation(entry, "decision_feedback", status, message["created_at"], refs,
                complete=complete, original_ref=receipt)


def p004(folder, scope, cut):
    cut = string(cut, "--cut")
    check(cut in {"before", "after"}, "P004 --cut must be before or after")
    string(scope.get("project_id"), "P004 requires its verified --project ID")
    run, = read(folder, "runs.json")
    issue = run["issue_id"]
    scope.update(workspace_id=run["workspace_id"], issue_id=issue)
    notes = index_by(read(folder, "thread.json"), "id")
    trigger = notes[run["trigger_comment_id"]]
    approval = notes[trigger["parent_id"]]
    review = notes[approval["parent_id"]]
    check(all(row["issue_id"] == issue for row in (trigger, approval, review))
          and at(review) <= at(approval) <= at(trigger) <= at(run, "started_at")
          and trigger["author_type"] == review["author_type"] == "agent"
          and trigger["author_id"] == review["author_id"]
          and approval["author_type"] == "member" and approval["content"].strip() == "高于新标准，就放行"
          and (run.get("attribution", {}).get("originator") or {}).get("id") == approval["author_id"]
          and f"](mention://agent/{run['agent_id']})" in trigger["content"],
          "P004 approval, same-card delegation, or original assignee mismatch")
    exact_wav = re.search(r"`(T\d+_\d+_\d+-fresh\d+)`，SHA-256 `([0-9a-f]{64})`", trigger["content"])
    reviewed_wav = re.search(r"实取原附件 `([a-f0-9-]+)`，SHA-256 `([0-9a-f]{64})`", review["content"])
    check(exact_wav and reviewed_wav and exact_wav[2] == reviewed_wav[2],
          "P004 exact WAV not bound to approval")
    attempt, sha = exact_wav.groups()
    slot = attempt.split("-")[0]
    frozen = re.search(r"冻结 (v\d+) TSV SHA-256 `([0-9a-f]{64})`", review["content"])
    check(frozen, "P004 review lacks frozen source")
    version, source_sha = frozen.groups()
    wavs = list((folder / "wav").glob(f"*_{attempt}.*.wav"))
    check(len(wavs) == 1 and hashlib.sha256(wavs[0].read_bytes()).hexdigest() == sha,
          "P004 source WAV digest mismatch")
    index_path = f"{cut}/audio-index.json"
    index = read(folder, index_path)
    check((index["schema"], index["issue_id"], index["text_version"], index["source_sha256"])
          == ("clou101.audio-index.v1", issue, version, source_sha), f"{index_path}: index scope mismatch")
    matches = [piece for piece in index["pieces"] if piece["source_slot"]["id"] == slot]
    remaining = list(index_by(index["unresolved"], "source_slot"))
    cutoff = run["started_at"]
    completion = dict(action="scan_remaining", owner=run["agent_id"], remaining=remaining, reservations=[])
    entry = item(scope, trigger["id"], run["agent_id"], "adopt_exact_source_wav", attempt, slot,
                 version, trigger, approval, ["adoption_index"], completion)
    entry["origin"]["refs"].extend([comment_ref(review), f"multica:attachment:{reviewed_wav[1]}"])
    if cut == "before":
        if not matches and slot in remaining:
            observation(entry, "adoption_index", "in_flight", cutoff, [run_ref(run), f"export:{index_path}"],
                        original_ref=run_ref(run))
        else:
            observation(entry, "adoption_index", "conflict", cutoff, [f"export:{index_path}"])
        return cutoff, [entry]

    returned, = [note for note in notes.values() if note.get("source_task_id") == run["id"]
                 and note.get("parent_id") == trigger["id"]]
    cutoff = returned["created_at"]
    check((returned["issue_id"], returned["author_id"]) == (issue, run["agent_id"])
          and at(run, "started_at") <= at(returned) <= at(run, "completed_at"),
          "P004 return does not belong to the registration Run")
    attachments = index_by(returned["attachments"], "filename")
    index_file, receipt_file = [attachments[key] for key in ("audio-index.json", "p004-adoption.json")]
    check(all((attachment["issue_id"], attachment["workspace_id"], attachment["comment_id"])
              == (issue, scope["workspace_id"], returned["id"]) for attachment in (index_file, receipt_file)),
          "P004 index or adoption attachment scope mismatch")
    receipt = read(folder, "receipt/p004-adoption.json")
    refs = [comment_ref(returned), f"multica:attachment:{index_file['id']}",
            f"multica:attachment:{receipt_file['id']}"]
    if (len(matches) == 1 and slot not in remaining and matches[0]["sha256"] == sha
            and matches[0].get("adoption") == receipt
            and (receipt["issue_id"], receipt["text_version"], receipt["source_sha256"],
                 receipt["source_slot"], receipt["attempt_key"], receipt["wav_sha256"], receipt["scope"],
                 receipt["authorization_comment_id"], receipt["authorization_issue_id"],
                 receipt["registration_trigger_comment_id"], receipt["registration_run_id"],
                 receipt["independent_review_comment_id"], receipt["run_id"], receipt["wav_attachment_id"])
            == (issue, version, source_sha, slot, attempt, sha, "exact_source_wav", approval["id"], issue,
                trigger["id"], run["id"], review["id"], matches[0]["run_id"], reviewed_wav[1])):
        completion["reservations"] = receipt["pending"]
        observation(entry, "adoption_index", "confirmed", cutoff, refs, complete=True, original_ref=refs[-1])
    else:
        observation(entry, "adoption_index", "conflict", cutoff, refs)
    return cutoff, [entry]


def load_export(args):
    scope = {"instance_id": string(args.instance, "--instance")}
    if args.project:
        scope["project_id"] = args.project
    folder = Path(args.input)
    if args.export == "clou48":
        cutoff, items = clou48(folder, scope, args.run, args.cut)
    else:
        check(not args.run, "P004 export already identifies the registration Run")
        cutoff, items = p004(folder, scope, args.cut)
    return dict(schema_version=1, scope=scope, cutoff=cutoff, items=items)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="historical export directory")
    parser.add_argument("--export", choices=("clou48", "p004"), required=True)
    parser.add_argument("--instance", required=True, help="verified Multica instance for the export")
    parser.add_argument("--project", help="verified project ID (required for the P004 export)")
    parser.add_argument("--run", help="CLOU-48 Run ID")
    parser.add_argument("--cut", required=True, help="CLOU-48 start/message sequence or P004 before/after")
    parser.add_argument("--normalize", action="store_true", help="emit the validated v1 JSON snapshot")
    args = parser.parse_args()
    try:
        snapshot = load_export(args)
        result = preview_continuation(snapshot)
        print(json.dumps(snapshot if args.normalize else result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        parser.exit(2, f"{parser.prog}: {args.input}: {exc}\n")


if __name__ == "__main__":
    main()
