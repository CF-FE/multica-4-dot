"""CLOU-48. fetch reads Multica; replay uses only exported evidence and temporary SQLite."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from decision_loop.checkpoint import Checkpoint

WORKSPACE = "e25be43b-82b6-419d-9085-bb5c5700b1af"
PROJECT = "475b0f30-b363-428f-85ac-d95fc12fa1ee"
ISSUE = "01a1fc36-1ef1-7d6d-aae3-d704032f796d"
REQUEST = "role-dedicated-research-20261121-v1"
DECISION = "a4eea797-995b-40a7-ba69-2256b07bb79f"
NOTES = ["01a1fc52-0424-7d26-9114-47c2508efc7a", "01a1fc54-6edc-7a6a-af75-8635e588048b",
         "01a1fc58-83e5-7acd-9697-f18456e981cf"]
MISSED = ["01a1fc53-c902-791b-98aa-77c1e0c10ba5", "01a1fc57-becf-7e25-84c1-4ff1a2a70ca8"]
LAST = "01a1fc58-83f6-7b5f-9fe7-665553a850d8"
EARLIER = "01a1fc54-6eea-7645-bbee-50266ef9238c"


def fetch(folder):
    folder.mkdir(parents=True, exist_ok=True)
    queries = {"comments": ["comment", "list", ISSUE, "--full"], "runs": ["runs", ISSUE]}
    queries.update({run: ["run-messages", run] for run in [*MISSED, LAST, EARLIER]})
    for name, query in queries.items():
        data = subprocess.check_output(["multica", "--workspace-id", WORKSPACE, "issue", *query, "--output", "json"])
        (folder / f"{name}.json").write_bytes(data)


def missing(events, snapshot):
    # Missing/ambiguous authority readback permits reconciliation, never a new write.
    if snapshot is None or (snapshot["project_id"], snapshot["request_id"], snapshot["decision_id"],
                            snapshot["subject_ref"]["issue_id"]) != (PROJECT, REQUEST, DECISION, ISSUE):
        return None
    current = {r["event_id"] for r in snapshot["feedback"]
               if r["is_current"] and r["revision"] == 1 and r["receipt_id"]
               and r["subject_ref"]["issue_id"] == ISSUE and DECISION in r["decision_ids"]}
    return [event for event in events if event not in current]


def replay(folder):
    def read(name):
        return json.loads((folder / f"{name}.json").read_bytes())

    def response(message):
        # The logger also appends a rendering after the first structured object.
        return json.JSONDecoder().raw_decode(message["output"])[0]

    notes = {r["id"]: r for r in read("comments")}
    runs = {r["id"]: r for r in read("runs")}
    lines = [[line for line in notes[n]["content"].splitlines() if line.startswith("{")] for n in NOTES]
    assert len(lines[0]) == 2 and lines[0] == lines[1]
    events = [json.loads(line)["event_id"] for line in lines[0]]
    assert events == [REQUEST + ".application", REQUEST + ".result"]
    changed_input = [json.loads(json.loads(line)["event_json"]) for line in lines[2]]
    assert [x["event_id"] for x in changed_input] == events
    assert all(type(x["revision"]) is int and x["revision"] == 1 for x in changed_input)
    assert all(json.loads(line)["revision"] == "1" for line in lines[0])
    print("相同两段 JSON 再交一次；正文字符（不含换行）", sum(map(len, lines[0])))

    def reopen(path):
        return Checkpoint(path, workspace_id=WORKSPACE, project_id=PROJECT, issue_id=ISSUE,
                          checkpoint_id=REQUEST, caller_scope="role-research-offline")

    with TemporaryDirectory() as tmp:
        db = Path(tmp) / "checkpoint.sqlite"
        key = "missing-feedback"
        reopen(db).freeze("return", key, {"request": REQUEST, "origin": NOTES[0], "events": events})
        # At each start the native path knows only its own trigger and the visible comments.
        for run_id in [*MISSED, LAST]:
            run = runs[run_id]
            note = notes[run["trigger_comment_id"]]
            assert note["issue_id"] == run["issue_id"] == ISSUE
            assert note["created_at"] <= run["started_at"]
            assert DECISION in note["content"] and REQUEST in note["content"]
            native_events = []
            for line in note["content"].splitlines():
                if line.startswith("{"):
                    row = json.loads(line)
                    if "event_json" in row:
                        row = json.loads(row["event_json"])
                    native_events.append(row["event_id"])
            saved = reopen(db).entry("return", key)["input"]
            assert native_events == saved["events"] and saved["request"] == REQUEST
        print("两次空交付与最终成功 Run：3/3 从各自触发评论恢复同一请求与两项预期回执")
        for run, trigger in zip(MISSED, NOTES):
            r = runs[run]
            assert r["status"] == "completed" and r["trigger_comment_id"] == trigger
            assert r["issue_id"] == ISSUE and r["agent_id"] == runs[LAST]["agent_id"]
            assert runs[r["attribution"]["rerun_of_task_id"]]["status"] == "cancelled"
            msgs = read(run)
            assert not any(m["type"] == "tool_use" for m in msgs)
            texts = [m["content"] for m in msgs if m["type"] == "text"]
            assert len(texts) == 1 and any(c["content"] == texts[0] and c["source_task_id"] == run
                                           for c in notes.values())
            cp = reopen(db)
            pending = cp.entry("return", key)["input"]["events"]
            assert missing(pending, None) is None
            print(run, "原生 completed，无业务调用；恢复原号核账，尚不能发送")
        earlier = {r["seq"]: r for r in read(EARLIER)}
        final = {r["seq"]: r for r in read(LAST)}
        pending = reopen(db).entry("return", key)["input"]["events"]
        # Earlier Run's first query occurred after the first missed return and before the second.
        for m, first, last in [(earlier[16], MISSED[0], MISSED[1]), (final[7], MISSED[1], LAST)]:
            assert m["created_at"] > runs[first]["completed_at"]
            if last != LAST:
                assert m["created_at"] < runs[last]["started_at"]
            assert missing(pending, response(m)) == events
        before, confirmed = response(final[7]), response(final[22])
        assert missing(pending, before) == events and missing(pending, confirmed) == []
        confirmed_receipts = {r["event_id"]: r["receipt_id"] for r in confirmed["feedback"]}
        for q, ans, event in [(13, 14, events[0]), (17, 18, events[1])]:
            assert final[q]["call_id"] == final[ans]["call_id"]
            receipt = response(final[ans])
            assert receipt["event_id"] == event and receipt["receipt_id"] == confirmed_receipts[event]
            assert receipt["received"] and not receipt["duplicate"]
        assert confirmed["coverage"]["scope_complete"] and confirmed["coverage"]["missing"] == 0
        attempts = [r["seq"] for r in final.values() if r["type"] == "tool_use"]
        assert attempts == [6, 13, 17, 21, 27, 35, 41]
        assert "failed" in final[28]["output"] and "invalid_request" in final[42]["output"]
        assert missing(pending, response(final[36])) == []
        # native_events comes from the final Run's trigger; pending comes from the reopened DB.
        for keys in (native_events, pending):
            calls = ["get_decision"]
            for event in missing(keys, before):
                calls.append(event)
            calls.append("get_decision")
            assert calls == ["get_decision", events[0], events[1], "get_decision"]
            outstanding = keys.copy()
            for seq in (14, 18):
                outstanding.remove(response(final[seq])["event_id"])
                assert outstanding == ([events[1]] if seq == 14 else [])
            assert not missing(keys, confirmed)
        reopen(db).save("return", key, {"confirmed": confirmed_receipts})
        assert reopen(db).load("return", key)["confirmed"] == confirmed_receipts
        print("实际工具调用 7；按同一读回收口 4（原生结果判断和单检查点均相同）")
        # Counterfactual restart after only one receipt, then after both, and a mismatched lookup.
        partial = dict(before, feedback=[confirmed["feedback"][0]])
        assert missing(pending, partial) == [events[1]]
        assert missing(pending, confirmed) == []
        assert missing(pending, dict(confirmed, request_id="other")) is None
        print("构造：只见采用回执时仅剩结果项；重投齐件不补写；异请求只对账")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["fetch", "replay"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    (fetch if args.mode == "fetch" else replay)(args.folder)
