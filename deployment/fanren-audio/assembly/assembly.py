"""11-07 canonical internal assembly reader. Only the owner relay may publish a selection."""
import argparse
import importlib.util
import json
import os
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
EPISODE = HERE.parent.parent
BATCH = "adopt-01a26d44-v1"
PREVIEW = EPISODE / "preassembly-01a26d44"
AUTH_SHA = "88d9d0763da7781e63db720a42697956c5da7bc07d2b9bf1f921ff885a7ecc56"
LEGACY_SHA = "b8f1fb6770c792884bd098dc3b8f0b4dcf893198b65481c3a9184403063b7ae3"


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def checked(path, digest):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == digest, f"digest mismatch: {path.name}")
    return data


def load_authority():
    path = HERE / "authority.py"
    module = importlib.util.module_from_spec(importlib.util.spec_from_file_location("owner", path))
    exec(compile(checked(path, AUTH_SHA), str(path), "exec"), vars(module))
    return module


def current_policy(path):
    raw = path.read_bytes()
    policy = json.loads(raw)
    keys = ["minimum_ratio_bps", "target_minimum_ratio_bps", "target_maximum_ratio_bps"]
    require(isinstance(policy, dict) and set(policy) == set(keys), "unknown policy")
    low, target, high = (policy[k] for k in keys)
    require(all(type(v) is int for v in policy.values()) and 0 < low <= target <= high, "invalid pace policy")
    return policy, sha256(raw).hexdigest()


def baseline(index, pins):
    # Reconstruct only the old report's gap labels for comparison, never change the live index.
    original = {g["source_slot"]: g for g in pins["original_gaps"]}
    live = {g["source_slot"]: g for g in index["unresolved"]}
    incoming = set(pins["source_bindings"])
    require(len(live) == len(index["unresolved"]) and incoming <= live.keys() <= original.keys(),
            "competing adoption, duplicate gap or lost historical slot")
    for tag in incoming:
        gap = original[tag]
        require(live[tag] in (gap, dict(gap, reason="BELOW_90_NEEDS_REPAIR")),
                f"unexplained gap change: {tag}")
    historical = [p for p in index["pieces"] if p["source_slot"]["id"] not in original]
    prior = dict(index, pieces=historical, unresolved=pins["original_gaps"])
    require(sha256(encode(prior)).hexdigest() == pins["baseline"], "historical assembly mismatch")


def replay(old, ctx, pins):
    r7 = old.r7
    active_dir = r7.PACE_DIR
    # Private module instance. The pinned reader still verifies its original policy,
    # measurement implementation, approval, Job, source WAV and all upstream receipts.
    ctx.controls.plain(HERE / "project-policy.json")
    checked(HERE / "project-policy.json", r7.auth.POLICY_SHA)
    try:
        r7.PACE_DIR = HERE
        result = old.assembly_plan(ctx)
    finally:
        r7.PACE_DIR = active_dir
    checked(old.RECORD, pins["p003_receipt"])
    index = result["audio_index"]
    baseline(index, pins)
    return result


def measure(r7, path, digest, text, policy):
    ref = r7.REFERENCE
    units = r7.frozen_count(text)
    m = r7.pace_tool.measure_wav(path, frozen_units=units,
                                 standard=dict(ref, minimum_ratio_bps=policy["minimum_ratio_bps"]))
    require(m["artifact_sha256"] == digest and m["sample_rate_hz"] == 24000
            and m["status"] == "meets_minimum", f"live pace or WAV failed: {path.name}")
    return dict(units=units, effective_frames=m["effective_frames"], estimated_basis_points=m["actual_ratio_bps"])


def origin(ctx, slot, voice, c, link, scope):
    key = slot["id"]
    if "registration_id" in link:
        root = EPISODE.parent / "audio-speed-state" / link["registration_id"] / f"r{link['revision']}" / key
    else:
        root = EPISODE / "cast-v1" / key
    for name in ("run.json", "request.json", "wave.json"):
        ctx.controls.plain(root / name)
    raw = (root / "run.json").read_bytes()
    terminal = sha256(raw).hexdigest()
    run = json.loads(raw)
    job = run["job"]
    req = json.loads(checked(root / "request.json", link["request_sha256"]))
    wav = json.loads((root / "wave.json").read_bytes())
    require(all(req[k] == scope[k] for k in ("issue_id", "source_sha256", "freeze_sha256", "episode", "text_version"))
            and req["source_slot"] == slot and req["preset"] == voice and req["spoken_text"] == c["text"]
            and all(run[k] == link[k] for k in ("run_id", "api_action", "request_sha256"))
            and terminal == link.get("terminal_sha256", terminal)
            and (job["pid"], job["actual_exit_code"], job["own_job_active_processes_after"]) == (c["job"], 0, 0)
            and wav["api_action"] == link["api_action"] and wav["sha256"] == c["source_sha256"],
            f"original Job or frozen binding drift: {key}")
    path = Path(wav["path"])
    require(path.parent == root, "outside original Job")
    ctx.controls.plain(path)
    checked(path, c["source_sha256"])
    return dict(source_path=str(path), terminal_sha256=terminal, pid=job["pid"],
                **{k: link[k] for k in ("run_id", "api_action", "request_sha256")})


def selection(old, ctx, pins, folder, policy):
    manifest = json.loads(checked(HERE / "manifest.json", pins["manifest_sha256"]))
    require(all(manifest[k] == old.SCOPE[k] for k in ("issue_id", "episode", "source_sha256", "freeze_sha256"))
            and manifest["version"] == old.SCOPE["text_version"]
            and manifest["baseline_audio_index_sha256"] == pins["baseline"], "freeze drift")
    slots = {s["id"]: s for s in ctx.slots}
    rows = old.engine.media_rows()
    added, measured = {}, {}
    for c in manifest["candidates"]:
        key = c["slot"]
        slot = slots[key]
        text, voice = old.media.validate_slot(slot, rows)
        require(key not in added and (text, slot["speaker"], slot["sha256"]) ==
                (c["text"], c["speaker"], c["text_sha256"]), f"invalid frozen slot: {key}")
        src = origin(ctx, slot, voice, c, pins["source_bindings"][key], old.SCOPE)
        path = folder / c["file"]
        require(path.parent == folder / "selected", "invalid selected path")
        ctx.controls.plain(path)
        measured[key] = measure(old.r7, path, c["sha256"], text, policy)
        require(all(c[k] == v for k, v in measured[key].items()), f"measurement mismatch: {key}")
        added[key] = dict(source_slot=slot, voice=voice, path=str(path), sha256=c["sha256"], frames=c["frames"],
                          bytes=path.stat().st_size, seconds=c["frames"]/24000, sample_rate=24000, channels=1, bits=16,
                          run_id=src["run_id"], api_action=src["api_action"], request_sha256=src["request_sha256"],
                          adoption=dict(batch=BATCH, version=c["version"], file=c["file"], original=src,
                                        source_sha256=c["source_sha256"], source_comment_id=c["source_comment_id"]))
    require(added.keys() == pins["source_bindings"].keys(), "incomplete selection")
    return added, measured


def combine(index, added):
    keys = [g["source_slot"] for g in index["unresolved"]]
    require(len(keys) == len(set(keys)) and added.keys() <= set(keys)
            and not any(p["source_slot"]["id"] in added for p in index["pieces"]), "competing selection")
    return dict(index, pieces=sorted([*index["pieces"], *added.values()],
                                     key=lambda p: (p["source_slot"]["turn"], p["source_slot"]["start"])),
                unresolved=[g for g in index["unresolved"] if g["source_slot"] not in added])


def verify(old, index):
    with old.assembly_voice(index):
        report, _ = old.media.check_index(SimpleNamespace(read_bytes=lambda: encode(index)), old.engine.media_rows())
    require(not report["errors"] and report["verified_pieces"] == len(index["pieces"])
            and {f"T{g['turn']}_{g['start']:03}_{g['end']:03}" for g in report["missing"]} ==
            {g["source_slot"] for g in index["unresolved"]}, f"media check failed: {report['errors']}")
    return report


def receipt(auth, proof, items, pins):
    run, comment = proof["run_id"], proof["comment_id"]
    line = auth.marker(run)
    auth.expected(comment, run, line)
    require(proof == dict(run_id=run, comment_id=comment, parent_id=proof["parent_id"], transfer=auth.TRANSFER, author_id=auth.base.OWNER,
                          revision=1, marker=line, content_sha256=sha256(line.encode()).hexdigest())
            and auth.base.uuid(proof["parent_id"]), "invalid saved authorization")
    return dict(schema="internal-selection.v1", issue_id=auth.ISSUE, project_id=auth.PROJECT,
                owner_comment_id=auth.OWNER_NOTE, owner_run_id=auth.OWNER_RUN, choice=auth.CHOICE,
                package_sha256=auth.PACKAGE, preassembly_sha256=auth.INDEX, binding_sha256=auth.BINDING,
                baseline=pins["baseline"], authorization=proof, manifest_sha256=pins["manifest_sha256"],
                policy_at_adoption="46084c62a2dc3446a59ffdad695e700645de97541c0bc9133c77f36c93515a8c",
                sources=pins["source_documents"],
                selections={key: dict(item["adoption"], sha256=item["sha256"]) for key, item in items.items()})


def inspect_live(old, auth, ctx, pins, folder=None):
    live = old.r7.PACE_DIR / "project-policy.json"
    ctx.controls.plain(live)
    policy, digest = current_policy(live)
    plan = replay(old, ctx, pins)
    index = plan["audio_index"]
    historical = next(p for p in index["pieces"] if old.is_p003(p))
    text, _ = old.media.validate_slot(historical["source_slot"], old.engine.media_rows())
    previous = measure(old.r7, Path(historical["path"]), historical["sha256"], text, policy)
    info = dict(historical_index=pins["baseline"], historical_policy=old.r7.auth.POLICY_SHA,
                applied_policy=digest, minimum_bps=policy["minimum_ratio_bps"], p003=previous)
    if folder is not None:
        added, info["measurements"] = selection(old, ctx, pins, folder, policy)
        index = combine(index, added)
        if folder == PREVIEW:
            checked(folder / "index.json", auth.INDEX)
            info["selection_state"] = "PREVIEW_ONLY"
        else:
            ctx.controls.plain(folder / "adoption.json")
            data = (folder / "adoption.json").read_bytes()
            proof = json.loads(data)["authorization"]
            require(data == encode(receipt(auth, proof, added, pins)), "adoption receipt drift")
            require({p.name for p in folder.iterdir()} == {"adoption.json", "selected"}
                    and {str(p) for p in (folder/"selected").iterdir()} == {v["path"] for v in added.values()},
                    "unexpected batch contents")
            info.update(selection_state="ADOPTED_INTERNAL", receipt_sha256=sha256(data).hexdigest(),
                        dispatch=proof["comment_id"], owner_run=proof["run_id"])
        info["selected"] = {k: dict(sha256=v["sha256"], version=v["adoption"]["version"],
                                     job=v["adoption"]["original"]["pid"]) for k, v in added.items()}
    else:
        info["selection_state"] = "AWAITING_OWNER"
    report = verify(old, index)
    require(current_policy(live)[1] == digest, "policy changed during validation")
    return dict(plan, audio_index=index, state=report["status"].upper()), dict(report, **info)


def publish(stage, root):
    # Same-volume, immutable directory; Windows rename refuses an existing target.
    try:
        stage.rename(root)
    except OSError:
        if not root.is_dir():
            raise
        return False
    return True


def commit(old, auth, ctx, pins, root, args):
    require(sys.platform == "win32" and os.environ.get("SSH_CONNECTION") and not sys.stdin.isatty()
            and not sys.stdout.isatty() and HERE == EPISODE/"tools"/"assembly-v2",
            "official non-PTY owner SSH route required")
    auth.expected(args.comment, args.run, auth.marker(args.run))
    inspect_live(old, auth, ctx, pins, PREVIEW)
    proof = auth.base.request_over_stdio(args.comment, args.run, auth.marker(args.run))
    with TemporaryDirectory(prefix=".stage-" + BATCH, dir=root.parent) as tmp:
        stage = Path(tmp) / BATCH
        (stage / "selected").mkdir(parents=True)
        for item in json.loads(checked(HERE / "manifest.json", pins["manifest_sha256"]))["candidates"]:
            source = PREVIEW / item["file"]
            ctx.controls.plain(source)
            with (stage / item["file"]).open("xb") as out:
                out.write(checked(source, item["sha256"]))
        live = old.r7.PACE_DIR / "project-policy.json"
        policy, digest = current_policy(live)
        items, _ = selection(old, ctx, pins, stage, policy)
        record = receipt(auth, proof, items, pins)
        require(digest == record["policy_at_adoption"], "adoption policy changed; reconcile")
        with (stage / "adoption.json").open("xb") as out:
            out.write(encode(record))
        _, report = inspect_live(old, auth, ctx, pins, stage)
        require(report["applied_policy"] == digest, "policy changed before publication")
        publish(stage, root)


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_subparsers(dest="mode", required=True)
    for mode in ("assembly-plan", "assembly-check", "preview"):
        modes.add_parser(mode)
    adopt = modes.add_parser("adopt")
    adopt.add_argument("comment")
    adopt.add_argument("run")
    modes.add_parser("assemble").add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    auth = load_authority()
    pins = json.loads(checked(HERE / "binding.json", auth.BINDING))
    old = auth.pinned(HERE.parent / "adopt_p003_r7.py", LEGACY_SHA)
    ctx = old.p023.b.h01.load_context()
    root = old.ROOT.parent / BATCH
    for path in (HERE, root.parent):
        ctx.controls.plain(path)
    require(pins["issue_id"] == old.SCOPE["issue_id"] == auth.ISSUE, "wrong episode")
    if not old.core.present(root):
        require(not any(root.parent.glob(".stage-" + BATCH + "*")), "staged write pending; reconcile first")
        if args.mode == "adopt":
            commit(old, auth, ctx, pins, root, args)
            require(old.core.present(root), "unknown write; reconcile original")
    folder = root if old.core.present(root) else (PREVIEW if args.mode == "preview" else None)
    plan, report = inspect_live(old, auth, ctx, pins, folder)
    if args.mode == "assemble":
        require(report["status"] == "ready", "incomplete episode: internal assembly held")
        out = args.out.resolve()
        require(out.parent == EPISODE and not old.core.present(out), "new episode output only")
        with old.assembly_voice(plan["audio_index"]):
            report = old.engine.build_audio(plan["audio_index"], out)
    old.engine.print_json(plan if args.mode == "assembly-plan" else report)


if __name__ == "__main__":
    main()
