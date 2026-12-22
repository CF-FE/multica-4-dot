"""Deterministic internal parent candidate. No model, dispatch, publication or automatic acceptance."""
from contextlib import closing
from datetime import datetime, timezone
import io
import os
import re
from pathlib import Path
import sys
import sqlite3
import wave
from types import SimpleNamespace

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import first_cast as fc
import first_division
from first_episode import load, canonical, digest, require, uuid
from role_cast import local
from role_source import source_slot
from managed_voice import RATE, MAX_WAV_BYTES


def _pair(parts, parent_id, row):
    turn = parent_id.split("_")[0][1:]
    text = row["spoken_text"]
    parent = source_slot(turn, row, 0, len(text))
    pair = sorted((p for p in parts.values() if p["parent"]["id"] == parent_id),
                  key=lambda p:p["slot"]["start"])
    require(parent["id"] == parent_id and len(pair) == 2, "missing split parent")
    a,b = pair
    boundary = a["slot"]["end"]
    require(type(boundary) is int and 0 < boundary < len(text)
            and a["projection"] == b["projection"] and re.fullmatch("[0-9a-f]{64}",a["projection"]),
            "mixed projections")
    for part,other,left,right in ((a,b,0,boundary),(b,a,boundary,len(text))):
        slot = source_slot(turn,row,left,right)
        require(parts.get(slot["id"]) == part and part["slot"] == slot and part["parent"] == parent
                and part["sibling"] == other["slot"]
                and part["byte_range"] == [len(text[:left].encode()), len(text[:right].encode())],
                "invalid segment coverage")
    return pair


def _pcm(path, expected):
    require(path.is_file() and path.stat().st_nlink == 1 and 44 < path.stat().st_size <= MAX_WAV_BYTES,
            "invalid input WAV")
    raw = path.read_bytes()
    require(digest(raw) == expected, "changed input WAV")
    with wave.open(io.BytesIO(raw),"rb") as stream:
        frames = stream.getnframes()
        pcm = stream.readframes(frames)
        require(stream.getparams()[:3] == (1,2,RATE) and stream.getcomptype()=="NONE"
                and len(raw)==44+frames*2 and len(pcm)==frames*2 and any(pcm), "invalid PCM")
    return pcm


def _review(item, notes, result):
    spec = item.spec
    for name,decision,author in (("review","pass","reviewer"),("adoption","adopt","lead")):
        fc.review(notes[name],spec["issue_id"],result,decision,spec[author],item.read)


def _confirm(item):
    from first_reconcile import FIRST_ISSUE, ledger_history
    issue=item.spec["issue_id"]
    require(item.binding["issue_id"]==issue,"different issue")
    if issue==FIRST_ISSUE:
        proof=ledger_history(issue,item.slot,item.binding["registration_id"],item.recording_action)
        require(proof["debited"] and proof["pending"] is None
                and proof["binding_sha256"]==digest(canonical(item.binding)),
                "missing matching settled debit")
        if item.slot not in item.spec["selected"]:
            require(proof["latest"] and all(int(n)<=item.retry for n in item.spec["decisions"].get(item.slot,{})),
                    "later or unresolved segment attempt; reconcile")
        return
    quota = fc.first_quota
    quota.confirm(item.folder,item.binding,item.recording_action)
    if item.slot in item.spec["selected"]:
        return
    # A late approval has no pinned selection. Reject any unaccounted attempt
    # rather than using a historical debit as evidence that this is the latest.
    path = item.folder/"first-quota.sqlite3"
    quota._check_path(path)
    quota._sidecars(path,False)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        rows = db.execute("SELECT registration, action FROM debits WHERE slot=?",(item.slot,)).fetchall()
    require(len(rows)==item.retry+1 and (item.binding["registration_id"],item.recording_action) in rows
            and sum(action==quota.PRODUCE for _,action in rows)==1
            and sum(action==quota.REWORK for _,action in rows)==item.retry
            and all(int(n)<=item.retry for n in item.spec["decisions"].get(item.slot,{})),
            "later or unresolved segment attempt; reconcile")


def _child(item, part, notes):
    require(item.binding["segment"]==part, "changed approved split")
    _confirm(item)
    result = item.observed()
    key = part["slot"]["id"]
    require(result["status"]=="complete" and result["slot_id"]==key==item.slot
            and result["registration_id"]==item.binding["registration_id"]
            and item.binding["text_sha256"]==part["slot"]["sha256"]
            and digest(canonical(result["generation_plan"]))==part["plan_sha256"],
            "unconfirmed or changed segment")
    _review(item, notes, result)
    path = local(item.output/(key+".wav"), item.root)
    require(path == Path(result["wav_path"]), "unexpected segment output")
    pcm = _pcm(path,result["wav_sha256"])
    evidence = dict(slot=part["slot"],byte_range=part["byte_range"],plan=part["plan_sha256"],
                    registration=result["registration_id"],attempt=item.retry,run=uuid(result["run_id"]),
                    terminal=result["terminal_sha256"],wav=result["wav_sha256"],
                    review=notes["review"],adoption=notes["adoption"],frames=len(pcm)//2)
    return pcm,evidence,result


def _render(left,right):
    buf = io.BytesIO()
    with wave.open(buf,"wb") as dst:
        dst.setparams((1,2,RATE,0,"NONE","NONE"))
        dst.writeframes(left+right)
    return buf.getvalue()


def _save(folder, turn, raw, receipt):
    base = local(folder/"joined-v1",folder)
    base.mkdir(exist_ok=True)
    target = local(base/("P"+turn),folder)
    files = {"parent.wav":raw,"receipt.json":canonical(receipt)}
    try:
        target.mkdir()
    except FileExistsError:
        pass  # Never repair or replace a partial or conflicting attempt.
    else:
        for key,data in files.items():
            with (target/key).open("xb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
    require({p.name for p in target.iterdir()} == files.keys(), "incomplete parent, reconcile")
    for key,data in files.items():
        path = local(target/key,folder)
        require(path.is_file() and path.stat().st_nlink==1 and path.stat().st_size==len(data)
                and path.read_bytes()==data, "conflicting parent, reconcile")
    return receipt


def _actor(spec,run):
    import guard_writer
    actor, _, _ = guard_writer.resolve("recording.claim")
    fc.first_identity.verify(spec,actor,uuid(run),datetime.now(timezone.utc))


def _window(spec, run, window, dispatch):
    """Verify the current assigned dispatch. Never create an assembly reservation."""
    def read(*args):
        return fc.EpisodeCast.read(SimpleNamespace(spec=spec), *args)
    issue = spec["issue_id"]
    card = fc.current_project(spec, read)
    require(card["assignee_type"]=="agent" and card["assignee_id"]==spec["writer"]
            and card["status"]=="in_progress" and card["blocked_count"]==0, "writer changed")
    writer = read("agent","get",spec["writer"])
    require(writer["id"]==spec["writer"] and writer["workspace_id"]==spec["workspace_id"]
            and writer["runtime_id"]==spec["writer_runtime"] and not writer.get("archived_at")
            and writer["permission_mode"]=="private" and not writer.get("invocation_targets")
            and writer["max_concurrent_tasks"]==1, "writer scope drift")
    first_division.authorized(spec,read)
    if "dispatch_pins" in spec:
        fc.attest(spec,read)
    rows = read("issue","comment","list",issue,"--full")
    note, = [x for x in rows if x["id"]==uuid(dispatch)]
    prefix = "/note\nFANREN-ROLE-DISPATCH/1 "
    require(note["content"].startswith(prefix) and note["author_type"]=="agent"
            and note["issue_id"]==issue and note["revision"]==1 and not note.get("deleted_at")
            and note["source_task_id"]==run and note["author_id"]==spec["writer"], "wrong dispatch")
    coords = load(note["content"][len(prefix):].encode())
    require(all(coords[k]==spec[k] for k in ("workspace_id","project_id","issue_id"))
            and coords["owner_id"]==spec["writer"] and coords["run_id"]==run
            and coords["window_id"]==uuid(window), "foreign dispatch")
    fc.shared_window(read,coords)
    return coords


def history(issue,parent_slot,run):
    """Existing parent metadata only. No source files, audio samples, reservation or recovery writes."""
    spec = fc.installed(issue)
    _actor(spec,run)
    rule = first_division.RULE
    require(issue==first_division.ISSUE and parent_slot==rule["parent"] and
            spec["directory"]=="clou"+str(spec["issue_number"])+"-"+spec["episode"].replace("-",""),
            "different episode")
    root = fc.work_root(spec,history=True)
    folder = local(root/spec["directory"]/"joined-v1"/("P"+rule["turn"]), root)
    if not folder.exists():
        return dict(status="not_observed", execution_permitted=False)
    require({p.name for p in folder.iterdir()}=={"receipt.json","parent.wav"}, "partial join, reconcile")
    note = local(folder/"receipt.json",root)
    wav = local(folder/"parent.wav",root)
    require(note.is_file() and note.stat().st_nlink==1 and note.stat().st_size<=32768
            and wav.is_file() and wav.stat().st_nlink==1, "invalid parent inventory")
    raw = note.read_bytes()
    r = load(raw)
    require(r["schema"]=="fanren.joined-parent/v1" and r["issue"]==issue and
            r["parent"]["id"]==parent_slot and r["parent"]["sha256"]==rule["sha256"]
            and r["projection"]==spec["segments"]["projection"] and r["freeze"]==spec["freeze"]["sha256"]
            and r["status"]=="review_candidate" and re.fullmatch("[0-9a-f]{64}",r["wav"])
            and r["sample_rate"]==RATE and r["frames"]>r["join_frame"]>0
            and wav.stat().st_size==44+2*r["frames"], "parent metadata mismatch")
    return dict(status="metadata_only",receipt_sha256=digest(raw),reported_wav_sha256=r["wav"],
                frames=r["frames"],wav_verified=False,execution_permitted=False)


def _delivery(spec,second,original,current,approval,notes):
    if original==current:
        require(approval is None,"unexpected replacement dispatch")
        return
    require(approval and all(original[k]!=current[k] for k in current),
            "not the original second take; need an authorized current same-slot dispatch")
    record = dict(issue=spec["issue_id"],purpose="join_only",slot=second.slot,
                  registration=second.binding["registration_id"],projection=second.binding["segment"]["projection"],
                  original=original,current=current,decisions=notes)
    body = "/note\n\nFIRST-JOIN/1 "+canonical(record).decode()
    fc.native_note(spec["issue_id"],uuid(approval),spec["lead"],body,second.read)


def join(issue,parent_slot,run,window,dispatch,attempt,review,adoption,approval=None):
    spec = fc.installed(issue)
    _actor(spec,run)
    coords = _window(spec,run,window,dispatch)
    rule = first_division.RULE
    turn = rule["turn"]
    left_id,right_id = [f"T{turn}_{a:03}_{b:03}" for a,b in zip(rule["cuts"],rule["cuts"][1:])]
    require(issue==first_division.ISSUE and parent_slot==rule["parent"] and coords["slot_id"]==right_id,
            "wrong split or window")
    current = dict(run_id=run,window_id=window,dispatch_id=dispatch)
    first = fc.EpisodeCast(issue,left_id,spec["selected"][left_id],current,(right_id,int(attempt)))
    second = fc.EpisodeCast(issue,right_id,int(attempt),current)
    require(first.spec==second.spec==spec and first.profile==second.profile and first.folder==second.folder
            and coords["registration_id"]==second.binding["registration_id"],"release or registration changed")
    ticket = load(local(second.claim/"attempt.json",second.root).read_bytes())["ticket"]
    original = {k:uuid(ticket[k]) for k in current}
    require(ticket["registration_id"]==coords["registration_id"],"wrong original registration")
    pair = _pair(first.profile["segments"]["parts"],parent_slot,first.scope["rows"][turn])
    second.ensure_ready()
    left_notes = spec["decisions"][left_id][str(first.retry)]
    right_notes = dict(review=uuid(review),adoption=uuid(adoption))
    require(spec["selected"].get(right_id,second.retry)==second.retry and
            spec["decisions"].get(right_id,{}).get(str(second.retry),right_notes)==right_notes,
            "different selected take")
    _delivery(spec,second,original,current,approval,right_notes)
    children = [_child(first,pair[0],left_notes),_child(second,pair[1],right_notes)]
    (left, a, _), (right, b, right_result) = children
    require(a["registration"]!=b["registration"] and b["run"]==original["run_id"],"wrong take Run")
    raw = _render(left,right)
    receipt = dict(schema="fanren.joined-parent/v1", issue=issue,window=window,dispatch=dispatch,
                   original=original,join_run=run,join_approval=approval,
                   parent=pair[0]["parent"],
                   projection=pair[0]["projection"],freeze=first.profile["freeze_sha256"],
                   children=[a,b],sample_rate=RATE,join_frame=a["frames"],frames=a["frames"]+b["frames"],
                   added_frames=0,wav=digest(raw),status="review_candidate",
                   pending=["neighbor_listening","seam_and_pause","subtitle_offsets"])
    second.live()
    _delivery(spec,second,original,current,approval,right_notes)
    _review(second,right_notes,right_result)
    require(fc.installed(issue)==spec,"changed release")
    _confirm(second)
    second.ensure_ready()
    return _save(first.folder,turn,raw,receipt)


if __name__ == "__main__":
    require(os.name=="nt" and sys.flags.isolated and sys.flags.dont_write_bytecode,"managed Windows only")
    result = history(*sys.argv[2:]) if sys.argv[1]=="history" else join(*sys.argv[1:])
    print(canonical(result).decode())
