"""Fanren maintenance check. Read only, no Run identity or production write methods.

Replay stored observations, not current approval or eligibility. Only download the
two requested P028 attachments into an ephemeral directory. Never request a job.
"""
from collections import Counter
from datetime import datetime
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

ENGINE = Path(__file__).resolve().parents[1] / "production_cycle"
sys.path.insert(0, str(ENGINE))
import install

ROOT = install.ROOT
ORIGINAL = ROOT / "production" / "a45231ba32abd12ba15242e28e3b7eaa5b28c4e1b17b71b8c5f527bd6c7356a0"
POLICY = json.loads((ROOT / "pilot.json").read_bytes())
OWNER = POLICY["lead_id"]
LAST = "eb6515e9-6c85-5dc2-8074-0f50d591d18e"
PRIOR = "8294fa9e-a603-5c9d-a2e7-70e61167beb4"


def load(name, file):
    spec = spec_from_file_location(name, file)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read(*args):
    return json.loads(subprocess.check_output(
        ["multica", "--workspace-id", POLICY["workspace_id"], *args, "--output", "json"], timeout=40))


def returns():
    ops = load("review_return", ENGINE.parent/"dsh-ops/review_return.py")
    skill = ENGINE.parents[2]/"fanren-work/skills/qwen-tts-skill/scripts"
    assert (skill/"handoff_trace.py").read_bytes() == (ENGINE/"handoff_trace.py").read_bytes()
    tool = load("audio_return", skill/"audio_return.py")
    project = read("project", "get", POLICY["project_id"])
    for n, source, ack in [
            (122, "01a267f3-761d-7056-af78-e9e5ede39c0f", "01a267f6-e29d-79d4-8849-98d719149120"),
            (123, "01a2682f-65b6-79b0-be59-ae5a03c0f403", "01a26833-b175-725a-98ac-b321100448b3"),
            (125, "01a267df-5890-7890-a7f9-595d125c73c1", "01a267e1-514b-7647-affd-94327897aad6")]:
        card = read("issue", "get", f"CLOU-{n}")
        assert card["project_id"] == project["id"] and card["workspace_id"] == POLICY["workspace_id"]
        notes = read("issue", "comment", "list", card["id"], "--thread", source, "--full")
        tasks = read("issue", "runs", card["id"])
        for at in (["02:58:45", "03:00:00", None] if n == 123 else [None]):
            comments, runs = notes, tasks
            if at:
                cut = datetime.fromisoformat("2026-12-12T"+at+"+00:00")
                comments = [c for c in notes if datetime.fromisoformat(c["created_at"]) <= cut]
                runs = [dict(t) for t in tasks if datetime.fromisoformat(t["created_at"]) <= cut]
                for t in runs:
                    if t.get("completed_at") and datetime.fromisoformat(t["completed_at"]) > cut:
                        assert t["started_at"] and datetime.fromisoformat(t["started_at"]) <= cut
                        t.update(status="running", completed_at=None)
            args = (card, comments, runs, source, OWNER)
            result = tool.inspect_return(*args)
            assert result == ops.trace(*args)
            if at:
                # The historical cuts assume an open Issue. Never treat today's
                # closed Issue as eligible for recovery or modify the live card.
                gate = ops.inspect(dict(card, status="in_progress"), project, comments, runs, source, OWNER)
                assert (result["phase"],gate) == (("unconfirmed","missing") if at == "02:58:45"
                                                    else ("running","reconcile"))
                print(n, at, "simulated-open", result["phase"], gate)
            else:
                gate = ops.inspect(card, project, comments, runs, source, OWNER) if n != 125 else "read_only"
                if n == 123 and card["status"] == "done":
                    assert gate == "hold"
                print(n, "current", card["status"], result["phase"], gate)
                assert result["phase"] == "reply_linked" and any(k == ack for k, _ in result["replies"])
                if n == 123:
                    assert "01a26830-9391-75b9-9482-557195f817c8" in result["triggers"]
                    assert (ack, "01a26830-93ae-7d03-8ddd-de8149932f0f") in result["replies"]


class Archive:
    def __init__(self, root, db, runtime, host):
        self.root, self.db, self.runtime, self.host = root, db, runtime, host
        (root/"cycle/locks").mkdir(parents=True)
        self.issue = read("issue", "get", "CLOU-125")["id"]
        self.pilot = SimpleNamespace(current=self.recorded, policy=POLICY)
        self.select(LAST)

    def select(self, identifier):
        assert identifier in (LAST, PRIOR)
        prep, snapshot = self.db.execute("SELECT prepare,snapshot FROM fanren_outcome_units WHERE id=?",
                                         (identifier,)).fetchone()
        self.prep = json.loads(prep)
        self.site = self.runtime.Site.model_validate_json(snapshot)
        assert self.site.task_id == self.issue and self.host.route(self.db, identifier, POLICY) == "audio"
        # Only native read methods. No service client, writer, Run token or signed identity.
        t = self.thread = object.__new__(self.runtime.NativeThread)
        t.site, t.policy = self.site, POLICY
        t.native = ["multica", "--workspace-id", self.site.workspace_id]
        t.comments = t.read_comments(t.site.origin.parent_comment_id)

    def recorded(self, identifier, path):
        row, = self.db.execute("""SELECT receipt FROM fanren_outcome_outbox
            WHERE id=? AND operation='observe' AND receipt IS NOT NULL""", (identifier,)).fetchall()
        ack = json.loads(row[0])
        obs = ack["observation"]
        assert obs["registration_id"] == identifier and ack["current"]
        ref = dict(registration_id=identifier, revision=obs["revision"])
        if path == "/outcome":
            return dict(status=obs["outcome"], reference=ref)
        assert path == "/outcome/observations/"+str(obs["revision"])
        return dict(ack, reference=ref)

    def find_successor(self, identifier):
        return self.host.successor_id(self.db, identifier)

    def native(self, *args):
        if args[:2] != ("attachment", "download") or Path(args[-1]).parent != self.root/"cycle/locks":
            raise ValueError("expected only a temporary download")
        return json.loads(subprocess.check_output([*self.thread.native, *args], timeout=45,
                                                   stderr=subprocess.PIPE))


def main():
    if not __debug__:
        raise ValueError("replay requires assertions")
    audit = install.deploy(ROOT, "audit")
    release = ROOT/"production"/audit["candidate"]
    settings = json.loads((ROOT/"cycle/settings.json").read_bytes())
    sys.path[:0] = [str(release), str(ROOT/settings["scripts"]), str(ROOT/settings["runtime"])]
    from production_cycle import fanren
    import cover_outcome
    old = load("original", ORIGINAL/"production_cycle/entry.py")
    engine = load("original_engine", ORIGINAL/"production_cycle/engine.py")
    counts = Counter()
    with sqlite3.connect((ROOT/"source.sqlite3").as_uri()+"?mode=ro", uri=True) as db:
        db.execute("BEGIN")
        for identifier, in db.execute("SELECT id FROM fanren_outcome_units"):
            assert old.route(db, identifier, POLICY) == fanren.route(db, identifier, POLICY)
            child = fanren.successor_id(db, identifier)
            assert engine.successor_id(db, identifier) == child
            facts = fanren.local_result(db, identifier, POLICY)
            counts[facts["status"]] += 1
            assert not facts["pending"]
            if identifier.startswith("54b8ff25-"):
                assert facts["result"] == facts["observation"]["outcome"] == "not_met"
        print("matched routes and successors", audit, counts)
        with TemporaryDirectory() as tmp:
            host = Archive(Path(tmp).resolve(), db, cover_outcome, fanren)
            gate = load("candidate", release/"fanren-audio/pace_gate.py")
            replay = gate.recheck(host, LAST)
            print(replay["status"], replay["registration_id"], [v["actual_ratio_bps"] for v in replay["measurements"]])
            assert replay["registration_id"] == PRIOR and replay["status"] == "listening_required"
            assert [v["actual_ratio_bps"] for v in replay["measurements"]] == [6834, 7548]
    returns()


if __name__ == "__main__":
    main()
