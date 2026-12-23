"""Single designated POSIX scheduler, with a trusted native Win relay injected by the caller.

No CLI or implicit integration. Authorization must check original Run ownership, single
scheduler, scoped dispatch, supervisor, and prior unresolved claims before sending.
The relay rechecks the live Run, exact coordinates and expiry at the write boundary.
It signs as that Run and returns the actual comment UUID. No token crosses hosts.
"""
import json
import re
import os
import stat
from hashlib import sha256

import role_window as w
from role_window import require, uuid


def _coords(binding):
    keys = {*w.COORDS, "workspace_id", "project_id", "owner_id", "grant_id",
            "binding_sha256", "freeze_sha256"}
    result = {key:binding[key] for key in keys}
    require(result["issue_id"]==w.FIRST_ISSUE, "not an enrolled native window")
    for key, value in result.items():
        if key.endswith("sha256"):
            require(re.fullmatch("[0-9a-f]{64}",value), "invalid configured digest")
        elif key=="slot_id":
            w.slot(value)
        else:
            uuid(value)
    return result


def _sync(folder):
    fd=os.open(folder,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _save(path, request):
    with path.open("xb") as out:
        out.write(json.dumps(request,sort_keys=True).encode())
        out.flush()
        os.fsync(out.fileno())
    _sync(path.parent)


def _load(path):
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==os.getuid()
            and 0<info.st_size<16384,"invalid pending window")
    return json.loads(path.read_bytes())


def _request(coords, kind, parent, document):
    key=w.operation(kind,coords,parent if kind=="return" else "")
    body=w.note("单槽预约" if kind=="grant" else "单槽归还",document)
    return dict(kind=kind,coords=coords,schedule=w.SCHEDULE,parent=parent,content=body,operation=key)


def _paths(coords):
    pending=w.LOCK.with_suffix(".handoff")
    closed=pending.with_name(pending.name+"-"+w.operation("grant",coords)+".closed")
    return pending,closed


def _resolve(read, coords, supervisor, progress, ack=None, *, readonly=False):
    pending,closed=_paths(coords)
    require(callable(supervisor),"missing trusted supervisor")
    done=os.path.lexists(closed)
    folder=closed if done else pending
    _check_folder(folder)
    rows, history=w.snapshot(read,coords,supervisor=supervisor,progress=progress)
    result=_match(rows,history,coords,folder,done,ack)
    if not done and not readonly and result["status"] in ("returned", "failed_plan"):
        pending.rename(closed)
        _sync(closed.parent)
    return result


def _check_folder(folder):
    require(folder.resolve(strict=True)==folder and folder.is_dir()
            and folder.stat().st_uid==os.getuid() and not folder.stat().st_mode & 0o077,"unsafe handoff")


def _grant(folder):
    if os.path.lexists(folder/"transfer.json"):
        import t001_carry as old
        original=old.old_grant(folder)
        request=_load(folder/"transfer.json")
        require(w.payload(request["content"])["carry"]==old.LINK and
                dict(original["coords"],run_id=request["coords"]["run_id"])==request["coords"],
                "wrong continuation intent")
        return request
    return _load(folder/"grant.json")


def _match(rows,history,coords,folder,done,ack):
    """Compare original bytes with a single verified snapshot, never settle a pending return."""
    owner=coords["owner_id"]
    grants,endings=history[owner]
    held=[key for issued,returned in history.values() for key in issued.keys()-returned.keys()]
    grant=_grant(folder)
    require(grant["coords"]==coords,"different pending operation")
    matches=[key for key,value in grants.items() if w.matches(coords,value)]
    require(len(matches)==1, "unconfirmed or duplicate grant; do not resend")
    window=matches[0]
    closing=os.path.lexists(folder/"return.json")
    failed=os.path.lexists(folder/"failure.json")
    require(not (failed and closing) and (not done or closing or failed), "incomplete or conflicting handoff")
    def verify(key,request,kind,parent):
        row,=[r for r in rows if r["id"]==key]
        if kind=="grant":
            doc=w.payload(row["content"])
            require(w.instant(doc["ends_at"])-w.instant(doc["starts_at"])==w.WINDOW
                    and doc["operation_id"]==request["operation"] and doc["binding_sha256"]==coords["binding_sha256"]
                    and doc["grant_id"]==coords["grant_id"] and doc["freeze_sha256"]==coords["freeze_sha256"],
                    "different handoff identity")
        require(row["author_id"]==owner and row["source_task_id"]==coords["run_id"]
                and row["parent_id"]==parent and row["content"]==request["content"]
                and request==_request(coords,kind,parent,w.payload(row["content"])),
                "mismatched scheduler receipt")
    verify(window,grant,"grant",w.ROOT)
    if "carry" in w.payload(grant["content"]):
        import t001_carry as old
        require(endings.get(old.WINDOW)==(window,dict(status="transferred",to=window)),
                "unconfirmed transfer")
    result=dict(window_id=window,grant=grant["operation"],execution_permitted=False)
    if failed:
        require(window == w.FAILED_WINDOW and owner == w.FAILED_OWNER and window in endings
                and _load(folder/"failure.json") == _failure_request(coords),
                "unconfirmed planning failure; reconcile only")
        ident,doc=endings[window]
        require(doc == dict(status="failed_plan", evidence=w.FAILED_PROOF)
                and ack in (None,ident), "conflicting planning failure")
        return dict(result,status="failed_plan",failure_id=ident)
    if not closing:
        require(window not in endings and held==[window] and ack in (None,window),
                "unknown return or conflicting scheduler")
        active=grants[window]
        ready=not active["conflicts"] and not active.get("stopped") and active["starts_at"]<=w.now()<=active["ends_at"]-w.JOB_TIME
        return dict(result,status="observed" if ready else "reconcile")
    return_intent=_load(folder/"return.json")
    require(window in endings,"unconfirmed return; do not resend")
    ident,doc=endings[window]
    verify(ident,return_intent,"return",window)
    require(ack in (None,ident),"different return acknowledgement")
    return dict(result,status="returned",return_id=ident)


def _failure_request(coords):
    return dict(schedule=w.SCHEDULE,parent=w.FAILED_WINDOW,content=w.failure_note(),
                operation=w.operation("failed_plan",coords,w.FAILED_WINDOW))


def settle_failed_plan(read, post, coords, *, supervisor, progress, recheck):
    """One operator note after locked verification. A lost ACK only permits recovery."""
    values=_coords(coords)
    pending,closed=_paths(values)
    with w.claim_lock(wait=False):
        if os.path.lexists(closed) or os.path.lexists(pending/"failure.json"):
            previous=_resolve(read,values,supervisor,progress)
            require(previous["status"]=="failed_plan", "different original disposition")
            return previous
        prior=_resolve(read,values,supervisor,progress,readonly=True)
        grant=_load(pending/"grant.json")
        require(values["owner_id"] == w.FAILED_OWNER and prior["window_id"] == w.FAILED_WINDOW
                and prior["status"] == "reconcile"
                and sha256(grant["content"].encode()).hexdigest() == w.FAILED_GRANT_SHA
                and w.instant(w.payload(grant["content"])["ends_at"]) <= w.now(),
                "not the expired planning attempt")
        request=_failure_request(values)
        evidence=read("issue","comment","list",w.FIRST_ISSUE,"--full")
        proof=[]
        for ident in w.FAILED_REFS:
            row,=[r for r in evidence if r["id"]==ident]
            require(row["issue_id"]==w.FIRST_ISSUE and row["revision"]==1 and not row.get("deleted_at")
                    and not row.get("restricted") and not row.get("content_truncated"), "changed clearance")
            proof.append([ident,row["author_id"],row.get("source_task_id"),sha256(row["content"].encode()).hexdigest()])
        require(sha256(json.dumps(proof,separators=(",",":")).encode()).hexdigest()==w.FAILED_PROOF,
                "different failure evidence")
        require(recheck(dict(values),w.FAILED_PROOF) is True, "failed planning clearance unavailable")
        require(_resolve(read,values,supervisor,progress,readonly=True)==prior, "changed planning grant")
        _save(pending/"failure.json",request)
        ack=uuid(post(dict(request)))
        return _resolve(read,values,supervisor,progress,ack)


def recover(read,coords,*,supervisor,progress=None):
    """After a lost ACK only reconcile the original intent. No relay or new window."""
    with w.claim_lock():
        return _resolve(read,_coords(coords),supervisor,progress)


def current(read,spec,coords,operation,*,supervisor,authorize):
    """Operator side of the live readback. Never renew or create a reservation."""
    from functools import lru_cache
    import first_cast as fc
    import first_guard
    from first_episode import digest
    values=_coords(coords)
    ident=uuid(coords["window_id"])
    require(operation==w.operation("grant",values)
            and any(coords==fc.dispatch_fields(spec,values["slot_id"],attempt,values["run_id"],ident)
                    for attempt in range(3)), "unknown scheduler request")
    # The granting relay may still hold this lock. Never wait on our own
    # callback or treat a busy scheduler as a valid cached window.
    with w.claim_lock(wait=False):
        pending,_=_paths(values)
        require(not os.path.lexists(pending/"return.json"),"return already initiated")
        request=_grant(pending)
        require(request["operation"]==operation and authorize("read",dict(coords)) is True,
                "schedule is no longer current")
        # Cache only within this call. Re-read the board and original Guard on
        # each side of a prepare/consume boundary, even for identical coordinates.
        lookup=lru_cache(None)(read)
        card=fc.current_project(spec,lookup)
        require(card["assignee_type"]=="agent" and card["assignee_id"]==spec["writer"]
                and card["status"]=="in_progress" and card["blocked_count"]==0,"assignment changed")
        posted=fc.attest(spec,lookup)
        run,=[r for r in read("issue","runs",spec["issue_id"],"--active") if r["id"]==values["run_id"]]
        require(run["status"]=="running" and run["issue_id"]==spec["issue_id"]
                and run["workspace_id"]==spec["workspace_id"] and run["agent_id"]==spec["writer"]
                and run["runtime_id"]==spec["writer_runtime"] and run["kind"]=="direct"
                and not run.get("trigger_comment_id") and not run.get("restricted"),"inactive direct Run")
        record=_resolve(read,values,supervisor,first_guard.schedule_index,readonly=True)
        require(record["window_id"]==ident and record["status"]=="observed"
                and _grant(pending)==request,"window no longer active")
        first_guard.confirm(spec,posted)
        return digest(request["content"].encode())


def exchange(read,relay,coords,*,runtime,authorize,supervisor,result=None,progress=None,transfer=False):
    values=_coords(coords)
    pending,closed=_paths(values)
    kind="grant" if result is None else "return"
    with w.claim_lock():
        require(not os.path.lexists(closed),"closed operation; use recover")
        if kind=="grant":
            require("window_id" not in coords and (transfer or not os.path.lexists(pending)),"existing handoff; use recover")
        else:
            prior=_resolve(read,values,supervisor,progress)
            require(prior["window_id"]==uuid(coords["window_id"]) and prior["status"]!="returned","wrong window")
            require(not os.path.lexists(pending/"return.json"),"existing return; use recover")
        scope = dict(values)
        if kind=="return":
            scope["window_id"]=coords["window_id"]
        require(callable(supervisor) and callable(relay) and authorize(kind,scope) is True,
                "missing scheduler authority")
        current,=[r for r in read("issue","runs",values["issue_id"],"--active") if r["id"]==values["run_id"]]
        require(current["status"]=="running" and current["agent_id"]==values["owner_id"]
                and current["runtime_id"]==uuid(runtime) and current["issue_id"]==values["issue_id"]
                and current["workspace_id"]==values["workspace_id"] and not current.get("restricted")
                and current["kind"]=="direct" and not current.get("trigger_comment_id"),
                "need verified direct native Run")
        _,history=w.snapshot(read,values,supervisor=supervisor,progress=progress)
        held=[key for grants,endings in history.values() for key in grants.keys()-endings.keys()]
        if kind=="grant":
            if transfer:
                import t001_carry as old
                old.pre_transfer(pending,history,values)
            require((transfer or not held) and not any(w.matches(values,g) for grants,_ in history.values() for g in grants.values()),
                    "occupied or existing operation")
            parent=w.ROOT
            start=w.now().replace(microsecond=0)
            doc=dict(resource=w.RESOURCE,status="granted", starts_at=w.iso(start),ends_at=w.iso(start+w.WINDOW),
                     operation_id=w.operation("grant",values),grant_id=values["grant_id"],
                     binding_sha256=values["binding_sha256"],freeze_sha256=values["freeze_sha256"],
                     **{k:values[k] for k in w.COORDS})
            if transfer:
                doc["carry"]=old.LINK
            else:
                pending.mkdir(mode=0o700)
                _sync(pending.parent)
        else:
            parent=coords["window_id"]
            require(held==[parent],"ambiguous window")
            doc=w.return_document(coords,result)
            w._terminal(doc,history[values["owner_id"]][0][parent],values["run_id"],values["owner_id"],supervisor)
        request=_request(values,kind,parent,doc)
        _save(pending/("transfer.json" if transfer and kind=="grant" else kind+".json"),request)
        ack=uuid(relay(request))
        return _resolve(read,values,supervisor,progress,ack)
