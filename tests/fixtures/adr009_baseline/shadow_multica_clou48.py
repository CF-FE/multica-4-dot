"""One offline handoff. Seed and compare run in separate processes over a historical export."""
import argparse
from datetime import datetime
import json
from pathlib import Path

from decision_loop.checkpoint import Checkpoint
from replay_multica_clou48 import DECISION, ISSUE, LAST, MISSED, NOTES, PROJECT, REQUEST, WORKSPACE, missing


def read(folder, name):
    return json.loads((folder / f"{name}.json").read_bytes())


def obligation(note):
    """Decode the two event formats used on this card. Keep references, never the write payload."""
    events = {}
    identities = set()
    for line in note["content"].splitlines():
        if not line.startswith("{"):
            continue
        row = json.loads(line)
        if "event_json" in row:
            row = json.loads(row["event_json"])
        if (row["project_id"] != PROJECT or row["subject_ref"]["issue_id"] != ISSUE
                or len(row["decision_ids"]) != 1 or str(row["revision"]) != "1"):
            raise ValueError("unexpected handoff scope or revision")
        kind = row["kind"]
        request, separator, suffix = row["event_id"].rpartition(".")
        if kind in events or not request or not separator or suffix != kind:
            raise ValueError("ambiguous event identity")
        identities.add((request, row["decision_ids"][0]))
        events[kind] = row["event_id"]
    if not events:
        return None
    if set(events) != {"application", "result"} or len(identities) != 1:
        raise ValueError("incomplete handoff")
    request, decision = identities.pop()
    return {"request": request, "decision": decision, "events": [events["application"], events["result"]]}


def next_step(binding, snapshot):
    if not binding:
        return "取回原委托"
    if (snapshot is None or snapshot["request_id"] != binding["request"]
            or snapshot["decision_id"] != binding["decision"]):
        return "核对原账"
    due = missing(binding["events"], snapshot)
    if due is None:
        return "核对原账"
    if due:
        return "待核办 " + ", ".join(event.rsplit(".", 1)[1] for event in due)
    if not snapshot["coverage"]["scope_complete"]:
        return "核对原账"
    return "交原验收人"


def run(mode, folder, db):
    notes = {n["id"]: n for n in read(folder, "comments")}
    runs = {r["id"]: r for r in read(folder, "runs")}
    first = runs[MISSED[0]]
    # Both paths know the original work item and role. The lookup key does not contain the answer.
    scope = dict(workspace_id=WORKSPACE, project_id=PROJECT, issue_id=ISSUE,
                 checkpoint_id="receipt-handoff", caller_scope=first["agent_id"])
    key = "original-obligation"
    if mode == "compare" and not db.is_file():
        raise ValueError("seed this pilot database before comparing")
    cp = Checkpoint(db.resolve(), **scope)
    if mode == "seed":
        note = notes[first["trigger_comment_id"]]
        assert note["id"] == NOTES[0] and note["issue_id"] == first["issue_id"] == ISSUE
        assert note["created_at"] <= first["started_at"]
        binding = obligation(note)
        if binding is None or (binding["request"], binding["decision"]) != (REQUEST, DECISION):
            raise ValueError("original obligation unavailable or outside this pilot")
        op, _ = cp.freeze("shadow", key, {"origin": note["id"], "obligation": binding})
        print("冻结一条检查点", op)
        return

    entry = cp.entry("shadow", key)
    if entry is None:
        raise ValueError("no checkpoint for this issue and role")
    saved = entry["input"]["obligation"]
    native = None
    for run_id in [*MISSED, LAST]:
        task = runs[run_id]
        note = notes[task["trigger_comment_id"]]
        assert task["issue_id"] == note["issue_id"] == ISSUE and task["agent_id"] == first["agent_id"]
        assert note["created_at"] <= task["started_at"]
        native = obligation(note)
        assert native == saved
    print("原件：3/3 次交接均从当时的触发评论取回同一委托")

    messages = {m["seq"]: m for m in read(folder, LAST)}
    before, final = [json.JSONDecoder().raw_decode(messages[i]["output"])[0] for i in (7, 22)]
    # Lose the immediate pointer, then let the native side also search the visible original card.
    cutoff = datetime.fromisoformat(messages[7]["created_at"].replace("Z", "+00:00"))
    earlier = [n for n in notes.values() if n["issue_id"] == ISSUE
               and datetime.fromisoformat(n["created_at"].replace("Z", "+00:00")) <= cutoff]
    candidates = [item for n in earlier if (item := obligation(n)) is not None]
    assert candidates and all(item == saved for item in candidates)
    partial = dict(final, feedback=[r for r in final["feedback"] if r["event_id"] == saved["events"][0]],
                   coverage={"scope_complete": False})
    scenarios = [
        ("原件／首次核账", native, before, "待核办 application, result", "待核办 application, result"),
        ("构造／触发引用缺失，原卡可回查", candidates[0], before, "待核办 application, result", "待核办 application, result"),
        ("构造／原委托各读取入口暂不可用，仅有部分回执", None, partial, "取回原委托", "待核办 result"),
        ("构造／原委托可查，下游读回未知", native, None, "核对原账", "核对原账"),
        ("构造／下游返回其他请求", native, dict(final, request_id="other"), "核对原账", "核对原账"),
        ("原件／最终齐件，按原生路径交回", native, final, "交原验收人", "交原验收人"),
    ]
    for title, source, snapshot, expected_native, expected_shadow in scenarios:
        baseline = next_step(source, snapshot)
        shadow = next_step(saved, snapshot)
        if (baseline, shadow) != (expected_native, expected_shadow):
            raise ValueError(f"{title}: {baseline!r}, {shadow!r}")
        print(f"{title} | 原生：{baseline} | 检查点：{shadow}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seed", "compare"))
    parser.add_argument("folder", type=Path, help="CLOU-48 read-only JSON export")
    parser.add_argument("db", type=Path, help="local SQLite file dedicated to this offline pilot")
    args = parser.parse_args()
    run(args.mode, args.folder, args.db)
