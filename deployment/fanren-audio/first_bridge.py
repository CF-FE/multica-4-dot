"""Same-authority single-slot handoff. No network endpoint, credentials or grant on import."""
from datetime import timedelta
from first_episode import canonical, digest, require, uuid
import role_window as w


# A release can install a reviewed read-only scheduler connection. An episode
# file, workstation environment or caller-provided "ready" flag cannot select it.
SCHEDULER = None


def sources():
    if SCHEDULER is None:
        return {}
    from first_provider import scheduler_terminal
    scheduler = SCHEDULER
    def terminal(key):
        return scheduler_terminal(key, read_terminal=scheduler.terminal,
                                  read_accounting=scheduler.accounting)
    return dict(supervisor=supervisor(terminal),progress=scheduler.index)


def supervisor(lookup):
    """Look up independent supervisor evidence by original coordinates, not by the posted verdict."""
    def check(owner, document):
        identity = {k:document[k] for k in (*w.COORDS,"window_id")}
        identity.update(owner_id=uuid(owner),resource=w.RESOURCE)
        proof=lookup(dict(identity))
        require(proof and proof["identity"]==identity and proof["pending"] is False
                and proof["supervisor_final"] is True and proof["processes_after"]==0
                and type(proof["processes_after"]) is int, "unsettled supervisor outcome")
        if document["result"]=="complete":
            require(proof["job_started"] is True and proof["debit_confirmed"] is True
                    and proof["generation_calls"]==1 and type(proof["generation_calls"]) is int
                    and type(proof["exit"]) is int and proof["exit"]==document["job_exit"]==0
                    and type(proof["pid"]) is int and proof["pid"]==document["job_pid"]>0
                    and proof["wav_sha256"]==document["wav_sha256"]
                    and proof["terminal_sha256"]==document["terminal_sha256"],
                    "different supervised job")
            receipts=proof["guard"]
            claim,production=receipts
            claim_task=identity["run_id"]
            if "transfer" in proof:
                import t001_carry as old
                require(proof["transfer"]==old.LINK and old.target(identity)
                        and claim["execution"]==old.CLAIM and production["execution"]==old.PRODUCE
                        and production["action"]=="recording.produce","different continuation")
                claim_task=old.RUN
            require(claim["action"]=="recording.claim" and production["action"] in
                    ("recording.produce","recording.rework") and len({uuid(r["execution"]) for r in receipts})==2
                    and claim["task"]==claim_task and production["task"]==identity["run_id"]
                    and all(r["status"]=="writer_returned"
                            and r["registration_id"]==identity["registration_id"] and r["used"] for r in receipts),
                    "unconfirmed original spends")
        else:
            require(document["result"]=="unclaimed" and proof["job_started"] is False
                    and proof["generation_calls"]==0 and type(proof["generation_calls"]) is int
                    and proof["debit_confirmed"] is False and proof["claim_consumed"] is False
                    and proof["guard_clear"] is True and proof["tickets_pending"] is False
                    and digest(canonical(proof))==document["supervisor_sha256"],
                    "missing independent proof of no start")
        return True
    return check


def dispatch(spec,run,slot,attempt,window=None):
    """Derive the permitted coordinates from the installed issuance, never from the remote request."""
    from first_cast import dispatch_fields
    require(spec["issue_id"]==w.FIRST_ISSUE and spec["enabled"] is True,
            "not an active managed dispatch")
    return dispatch_fields(spec,slot,attempt,run,window)


def relay(request,expected,*,runtime,read,post,authorize,confirm,clock=w.now):
    """Called inside the original Win Run only by the authenticated, single scheduler transport.

    The transport owns a single delivery. There is deliberately no polling or retry here.
    """
    from first_window import _coords,_request
    kind=request["kind"]
    require(kind in ("grant","return"),"unknown window action")
    coords=_coords(expected)
    require(coords["issue_id"]==w.FIRST_ISSUE and request["coords"]==coords,
            "unexpected scheduler target")
    document=w.payload(request["content"])
    require(document and document["resource"]==w.RESOURCE and
            all(document[k]==coords[k] for k in w.COORDS),"wrong window coordinates")
    if kind=="grant":
        extra=set()
        if "carry" in document:
            import t001_carry as old
            require(old.target(coords) and document["carry"]==old.LINK,"foreign transfer")
            extra.add("carry")
        parent=w.ROOT
        start,end=w.instant(document["starts_at"]),w.instant(document["ends_at"])
        now=clock()
        require("window_id" not in expected and document["status"]=="granted"
                and set(document)==extra|{*w.COORDS,"starts_at","ends_at","resource","status","operation_id",
                                     "grant_id","binding_sha256","freeze_sha256"}
                and document["operation_id"]==w.operation(kind,coords)
                and all(document[k]==coords[k] for k in ("binding_sha256","grant_id","freeze_sha256"))
                and start<=now<=start+timedelta(seconds=30) and end-start==w.WINDOW,
                "stale or different grant")
    else:
        parent=uuid(expected["window_id"])
        require(document["window_id"]==parent and document["status"]=="returned"
                and confirm(coords["owner_id"],document) is True,"unverified return")
    require(request==_request(coords,kind,parent,document),"changed window request")
    card=read("issue","get",coords["issue_id"])
    active,=read("issue","runs",coords["issue_id"],"--active")
    require(card["id"]==active["issue_id"]==coords["issue_id"] and card["status"]=="in_progress"
            and card["workspace_id"]==active["workspace_id"]==coords["workspace_id"]
            and card["project_id"]==coords["project_id"] and not card.get("archived_at")
            and card["assignee_type"]=="agent" and card["assignee_id"]==active["agent_id"]==coords["owner_id"]
            and active["kind"]=="direct" and not active.get("trigger_comment_id") and not active.get("restricted")
            and active["id"]==coords["run_id"] and active["status"]=="running"
            and active["runtime_id"]==uuid(runtime)
            and authorize(kind,dict(expected)) is True,"not the assigned direct Run")
    return uuid(post(w.SCHEDULE,parent,request["content"],request["operation"]))


def verify(read,coords):
    """Recheck both the native view and the current original scheduler before any protected input."""
    from first_window import _coords
    require(SCHEDULER is not None,"no approved cross-host scheduling connection")
    require(coords==dict(_coords(coords),window_id=uuid(coords["window_id"])),"unexpected window fields")
    rows,history=w.snapshot(read,coords,**sources())
    ident=uuid(coords["window_id"])
    owner=uuid(coords["owner_id"])
    require([key for grants,ends in history.values() for key in grants.keys()-ends.keys()]==[ident],
            "conflicting or missing window")
    row,=[r for r in rows if r["id"]==ident]
    record=w.payload(row["content"])
    start,end=w.instant(record["starts_at"]),w.instant(record["ends_at"])
    require(end-start==w.WINDOW and record["operation_id"]==w.operation("grant",coords)
            and all(record[k]==coords[k] for k in ("grant_id","freeze_sha256","binding_sha256"))
            and SCHEDULER.current(dict(coords),record["operation_id"])==digest(row["content"].encode()),
            "unconfirmed live scheduler receipt")
    return w.window(*history[owner],coords)
