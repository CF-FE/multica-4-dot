import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills/workspace-coordination/scripts"
CLI = SCRIPTS / "preview_continuation.py"
REPLAY = ROOT / "deployment/continuation-preview/replay_continuation.py"
FIXTURE = Path(__file__).resolve().parent / "fixtures/continuation_preview/handoff.json"
sys.path.insert(0, str(SCRIPTS))
try:
    from preview_continuation import preview_continuation
finally:
    sys.path.pop(0)


AT = "2026-12-08T00:00:00Z"
LATER = "2026-12-08T00:00:02Z"
FUTURE = "2026-12-08T00:00:20Z"
SCOPE = dict(instance_id="instance", workspace_id="workspace", project_id="project", issue_id="issue")


def evidence(binding, state, *refs, **fields):
    return dict(binding=copy.deepcopy(binding), state=state, observed_at=AT, refs=list(refs), **fields)


def item(item_id, *, source="ledger", state="not_accepted", origin="native", authorization="current"):
    target = dict(handoff_id="handoff-" + item_id, owner="operator", purpose="approved_use",
                  request="request", expected_result=item_id, version="v2")
    binding = dict(scope=SCOPE, target=target)
    return dict(id=item_id, target=target, required_sources=[source],
                origin=evidence(binding, origin, "comment:original"),
                authorization=evidence(binding, authorization, "registry:current"),
                readback=[evidence(binding, state, "ledger:evidence", source=source, complete=True)],
                completion=dict(action="handoff", owner="reviewer"))


def snapshot(*items):
    return dict(schema_version=1, cutoff=LATER, scope=SCOPE.copy(), items=list(items))


def write_json(folder, filename, value):
    path = folder / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def cli(path, *args, script=CLI):
    return subprocess.run([sys.executable, "-I", "-B", str(script), str(path), *args],
                          encoding="utf-8", capture_output=True)


class PreviewTest(unittest.TestCase):
    def test_partial_receipt_inflight_and_verified_absence_are_independent(self):
        confirmed, inflight, missing, unknown = [item(key) for key in ("done", "running", "missing", "unknown")]
        confirmed["readback"][0].update(state="confirmed", original_ref="receipt:already-adopted")
        inflight["readback"][0].update(state="in_flight", original_ref="job:existing", complete=False)
        unknown["readback"][0].update(complete=False)
        view = snapshot(confirmed, inflight, missing, unknown)
        original = copy.deepcopy(view)
        result = preview_continuation(view)
        self.assertEqual(view, original)
        self.assertEqual(preview_continuation(view), result)
        self.assertEqual([r["action"] for r in result["items"]],
                         ["handoff", "follow_existing", "continue_missing", "reconcile"])
        self.assertEqual(result["items"][0]["owner"], "reviewer")
        self.assertEqual(result["items"][0]["original_ref"], "receipt:already-adopted")
        self.assertEqual(result["items"][1]["original_ref"], "job:existing")
        self.assertEqual(result["items"][3]["resume_when"], "verify_readback_scope_and_acceptance")

    def test_cached_handoff_checks_current_qualification_only_for_affected_item(self):
        for state, action in [("current", "continue_missing"), ("unknown", "reconcile"),
                              ("revoked", "stop"), ("changed", "stop")]:
            with self.subTest(state=state):
                historical = item("historical", origin="cached", authorization=state)
                adopted = item("already-adopted")
                adopted["readback"][0].update(state="confirmed", original_ref="receipt:prior")
                actual = preview_continuation(snapshot(historical, adopted, item("other")))["items"]
                self.assertEqual([r["action"] for r in actual], [action, "handoff", "continue_missing"])
                if state == "unknown":
                    self.assertTrue(actual[0]["historical_obligation"])
                    self.assertEqual(actual[0]["resume_when"], "verify_current_action_and_owner")

    def test_old_version_and_changed_owner_do_not_override_current_scope(self):
        revised = item("revised")
        revised["readback"][0].update(state="confirmed", original_ref="old-receipt")
        revised["readback"][0]["binding"]["target"]["version"] = "v1"
        reassigned = item("reassigned")
        reassigned["authorization"]["binding"]["target"]["owner"] = "former_assignee"
        narrowed = item("narrowed")
        narrowed["authorization"]["binding"]["target"]["purpose"] = "old_use"
        result = preview_continuation(snapshot(revised, reassigned, narrowed, item("other")))["items"]
        self.assertEqual([row["reason"] for row in result], ["conflicting_readback",
                         "current_authorization_unverified", "current_authorization_unverified",
                         "verified_not_accepted"])

    def test_wrong_or_unavailable_scope_cannot_authorize_continuing(self):
        for scope_key in SCOPE:
            with self.subTest(scope_key=scope_key):
                due = item("due")
                due["readback"][0]["binding"]["scope"][scope_key] = "foreign-scope"
                self.assertEqual(preview_continuation(snapshot(due))["items"][0]["reason"],
                                 "conflicting_readback")
        due = item("due", origin="unknown")
        self.assertEqual(preview_continuation(snapshot(due))["items"][0]["reason"],
                         "original_handoff_unavailable")
        due = item("due")
        due["required_sources"].append("dispatch")
        self.assertEqual(preview_continuation(snapshot(due))["items"][0]["action"], "reconcile")

    def test_future_evidence_cannot_make_candidate_ready(self):
        due = item("due")
        due["readback"][0].update(observed_at=FUTURE, refs=["future-evidence"])
        result = preview_continuation(snapshot(due))["items"][0]
        self.assertEqual(result["action"], "reconcile")
        self.assertNotIn("future-evidence", result["evidence_refs"])
        due["authorization"]["observed_at"] = FUTURE
        self.assertEqual(preview_continuation(snapshot(due))["items"][0]["reason"],
                         "current_authorization_unverified")

    def test_receipt_ack_or_conflicting_observations_require_reconciliation(self):
        due = item("due")
        row = due["readback"][0]
        row.update(state="received", original_ref="receipt:one", complete=False)
        result = preview_continuation(snapshot(due))["items"][0]
        self.assertEqual(result["reason"], "receipt_pending_readback")
        self.assertEqual(result["original_ref"], "receipt:one")
        due["readback"].append(dict(row, original_ref="receipt:other"))
        self.assertEqual(preview_continuation(snapshot(due))["items"][0]["reason"], "conflicting_readback")

    def test_confirmed_receipt_and_outstanding_run_do_not_close_item(self):
        due = item("due")
        ledger = due["readback"][0]
        ledger.update(state="confirmed", original_ref="receipt:one")
        due["required_sources"].append("executor")
        due["readback"].append(dict(ledger, source="executor", state="in_flight", original_ref="job:two"))
        self.assertEqual(preview_continuation(snapshot(due))["items"][0]["action"], "reconcile")

    def test_cli_normal_entry_is_deterministic_and_reports_invalid_file_or_schema(self):
        first, second = cli(FIXTURE), cli(FIXTURE)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        view = json.loads(FIXTURE.read_bytes())
        self.assertEqual(json.loads(first.stdout), preview_continuation(view))
        self.assertEqual(json.loads(first.stdout)["items"][0]["action"], "continue_missing")
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            path = folder / "handoff.json"
            standalone = folder / CLI.name
            standalone.write_bytes(CLI.read_bytes())
            self.assertEqual(cli(FIXTURE, script=standalone).stdout, first.stdout)
            historical_flags = cli(FIXTURE, "--export", "clou48", script=standalone)
            self.assertEqual(historical_flags.returncode, 2, historical_flags.stderr)
            self.assertIn("unrecognized arguments", historical_flags.stderr)
            view["items"][0]["readback"][0]["complete"] = "true"
            write_json(folder, path.name, view)
            for command, detail in [(cli(path), "adoption-receipt.execution-ledger.complete"),
                                    (cli(folder / "missing"), "missing")]:
                self.assertEqual(command.returncode, 2, command.stderr)
                self.assertIn(detail, command.stderr)
                self.assertEqual(command.stdout, "")


RUN = str(UUID(int=1))
OLD_RUN = str(UUID(int=2))
ACTOR = str(UUID(int=3))
REVIEWER = str(UUID(int=4))
REQUEST = "request.v1"
DECISION = "decision-1"
UNIT = {"issue_id": SCOPE["issue_id"], "unit_id": "unit"}


def clou48_fixture(folder, *, remove_trigger=False):
    run = dict(id=RUN, issue_id=SCOPE["issue_id"], workspace_id=SCOPE["workspace_id"], agent_id=ACTOR,
               trigger_comment_id="current-comment", created_at=AT, started_at=AT, completed_at=FUTURE)
    old_run = dict(run, id=OLD_RUN, trigger_comment_id="old-comment")
    write_json(folder, "runs.json", [run, old_run])
    rows = [dict(event_id=f"{REQUEST}.{kind}", kind=kind, project_id=SCOPE["project_id"],
                 decision_ids=[DECISION], subject_ref=UNIT, revision=1)
            for kind in ("application", "result")]
    mention = f"[@Owner](mention://agent/{ACTOR})"
    comment = dict(id="current-comment", issue_id=run["issue_id"], author_id=REVIEWER, author_type="member",
                   created_at=AT, updated_at=AT,
                   content="\n".join([mention, *[json.dumps(dict(event_json=json.dumps(row))) for row in rows]]))
    old_comment = dict(comment, id="old-comment",
                       content="\n".join([mention, *[json.dumps(dict(row, revision="1")) for row in rows]]))
    write_json(folder, "comments.json", [old_comment] if remove_trigger else [comment, old_comment])
    read_tool = "mcp__decision-service-agent__get_decision"
    write_tool = "mcp__decision-service-agent__record_decision_feedback"

    def message(seq, tool, call_id, **fields):
        return dict(seq=seq, tool=tool, call_id=call_id, task_id=RUN, issue_id=run["issue_id"],
                    created_at=f"2026-12-08T00:00:{seq:02}Z", **fields)

    accepted = [dict(row, is_current=True, receipt_id=f"receipt-{i}") for i, row in enumerate(rows, 1)]
    initial = dict(project_id=SCOPE["project_id"], request_id=REQUEST, decision_id=DECISION,
                   subject_ref=UNIT, coverage=dict(scope_complete=False), feedback=[])
    complete = dict(initial, feedback=accepted,
                    coverage=dict(scope_complete=True, unknown=0, pending=0,
                                  application=dict(expected=1, received=1),
                                  result=dict(expected_ended=1, received=1)))
    messages = [
        message(1, read_tool, "get1", type="tool_use", input=dict(request_id=REQUEST)),
        message(2, read_tool, "get1", type="tool_result", output=json.dumps(initial)),
        message(3, write_tool, "send1", type="tool_use", input=dict(event_json=json.dumps(rows[0]))),
        message(4, write_tool, "send1", type="tool_result",
                output=json.dumps(dict(accepted[0], received=True, duplicate=True))),
        message(5, read_tool, "get2", type="tool_use", input=dict(request_id=REQUEST)),
        message(6, read_tool, "get2", type="tool_result", output=json.dumps(complete) + "\nrendering"),
    ]
    write_json(folder, RUN + ".json", messages)
    return messages


def p004_fixture(folder):
    slot, attempt = "T004_000_033", "T004_000_033-fresh2"
    wav = b"minimal synthetic WAV bytes for a digest check"
    sha = hashlib.sha256(wav).hexdigest()
    frozen = "d" * 64
    source = str(UUID(int=7))
    run = dict(id=RUN, issue_id=SCOPE["issue_id"], workspace_id=SCOPE["workspace_id"], agent_id=ACTOR,
               attribution=dict(originator=dict(id=REVIEWER)), trigger_comment_id="trigger",
               started_at=AT, completed_at=FUTURE)
    write_json(folder, "runs.json", [run])
    note = dict(issue_id=run["issue_id"], created_at=AT, author_type="agent", author_id="independent")
    review = dict(note, id="review", content=f"实取原附件 `{source}`，SHA-256 `{sha}`。冻结 v2 TSV SHA-256 `{frozen}`")
    approval = dict(note, id="allow", parent_id="review", author_type="member", author_id=REVIEWER,
                    content="高于新标准，就放行")
    trigger = dict(note, id="trigger", parent_id="allow",
                   content=f"[@Owner](mention://agent/{ACTOR}) `{attempt}`，SHA-256 `{sha}`")
    attachments = [dict(id=key, filename=name, issue_id=run["issue_id"],
                        workspace_id=run["workspace_id"], comment_id="result")
                   for key, name in [("index-ref", "audio-index.json"), ("receipt-ref", "p004-adoption.json")]]
    returned = dict(note, id="result", parent_id="trigger", source_task_id=RUN, author_id=ACTOR,
                    created_at=LATER, attachments=attachments)
    write_json(folder, "thread.json", [review, approval, trigger, returned])
    receipt = dict(issue_id=run["issue_id"], text_version="v2", source_sha256=frozen, source_slot=slot,
                   attempt_key=attempt, wav_sha256=sha, scope="exact_source_wav",
                   authorization_comment_id="allow", authorization_issue_id=run["issue_id"],
                   registration_trigger_comment_id="trigger", registration_run_id=RUN,
                   independent_review_comment_id="review", run_id=OLD_RUN, wav_attachment_id=source,
                   pending=["complete listening"])
    before = dict(schema="clou101.audio-index.v1", issue_id=run["issue_id"], text_version="v2",
                  source_sha256=frozen, pieces=[], unresolved=[dict(source_slot=slot), dict(source_slot="other")])
    after = dict(before, pieces=[dict(source_slot=dict(id=slot), sha256=sha, run_id=OLD_RUN, adoption=receipt)],
                 unresolved=[dict(source_slot="other")])
    write_json(folder, "before/audio-index.json", before)
    write_json(folder, "after/audio-index.json", after)
    write_json(folder, "receipt/p004-adoption.json", receipt)
    (folder / "wav").mkdir()
    (folder / "wav" / f"11-08_{attempt}.Dylan.rerecord.raw.wav").write_bytes(wav)
    return after


class ExportTest(unittest.TestCase):
    def test_clou48_real_layout_including_ack_cut_original_recovery_and_duplicate(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            args = ("--export", "clou48", "--instance", "instance", "--run", RUN)
            messages = clou48_fixture(folder, remove_trigger=True)

            def preview(cut):
                command = cli(folder, *args, "--cut", str(cut), script=REPLAY)
                self.assertEqual(command.returncode, 0, command.stderr)
                return json.loads(command.stdout)["items"]

            self.assertEqual([r["reason"] for r in preview("start")], ["acceptance_unknown"] * 2)
            self.assertEqual([r["action"] for r in preview(3)], ["follow_existing", "reconcile"])
            partial = preview(4)
            self.assertEqual([r["reason"] for r in partial], ["receipt_pending_readback", "acceptance_unknown"])
            self.assertIn("multica:comment:old-comment", partial[0]["evidence_refs"])
            self.assertEqual(partial[0]["original_ref"], "receipt-1")
            self.assertEqual(preview(5)[0]["reason"], "receipt_pending_readback")
            self.assertEqual([r["action"] for r in preview(6)], ["handoff", "handoff"])
            normalized = cli(folder, *args, "--cut", "6", "--normalize", script=REPLAY)
            self.assertEqual(normalized.returncode, 0, normalized.stderr)
            write_json(folder, "handoff.json", json.loads(normalized.stdout))
            self.assertEqual(json.loads(cli(folder / "handoff.json").stdout)["items"], preview(6))

            # A complete structured result can still be for a different request.
            result, _ = json.JSONDecoder().raw_decode(messages[-1]["output"])
            result["request_id"] = "other-request"
            messages[-1]["output"] = json.dumps(result)
            write_json(folder, RUN + ".json", messages)
            self.assertEqual([r["reason"] for r in preview(6)], ["conflicting_readback"] * 2)

    def test_new_trigger_without_verified_authority_cannot_reuse_prior_authority(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            clou48_fixture(folder)
            notes = json.loads((folder / "comments.json").read_bytes())
            current = next(note for note in notes if note["id"] == "current-comment")
            current["content"] = "原授权已撤回。"
            write_json(folder, "comments.json", notes)
            output = cli(folder, "--export", "clou48", "--instance", "instance", "--run", RUN,
                         "--cut", "6", script=REPLAY)
            self.assertEqual(output.returncode, 0, output.stderr)
            for result in json.loads(output.stdout)["items"]:
                self.assertEqual(result["reason"], "current_authorization_unverified")
                self.assertIn("multica:comment:current-comment", result["evidence_refs"])

    def test_p004_tracks_original_registration_scans_remaining_and_rejects_wrong_wav(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            after = p004_fixture(folder)
            args = ("--export", "p004", "--instance", "instance", "--project", "project")

            def preview(cut):
                command = cli(folder, *args, "--cut", cut, script=REPLAY)
                self.assertEqual(command.returncode, 0, command.stderr)
                return json.loads(command.stdout)["items"][0]

            first = preview("before")
            self.assertEqual(first["action"], "follow_existing")
            self.assertEqual(first["original_ref"], "multica:run:" + RUN)
            self.assertNotIn("multica:attachment:receipt-ref", first["evidence_refs"])
            settled = preview("after")
            self.assertEqual(settled["action"], "scan_remaining")
            self.assertEqual(settled["remaining"], ["other"])
            self.assertEqual(settled["reservations"], ["complete listening"])
            self.assertEqual(settled["original_ref"], "multica:attachment:receipt-ref")
            self.assertEqual(preview("after"), settled)
            after["pieces"][0]["sha256"] = "0" * 64
            write_json(folder, "after/audio-index.json", after)
            self.assertEqual(preview("after")["reason"], "conflicting_readback")


if __name__ == "__main__":
    unittest.main()
