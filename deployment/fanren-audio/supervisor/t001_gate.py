"""Operator-side observation for the first T001 take. Cannot issue tickets or launch a Job."""
from contextlib import contextmanager
import json
import os

import first_cast
import first_guard
import first_pair
import first_window
import role_window
from first_episode import canonical, digest, require, uuid


QUESTIONS = {
    "recording.claim": "01a29ccf-e83d-76c0-948b-545644402466",
    "recording.produce": "01a29ccf-eb29-7f15-b381-bc48aa58836a",
}
TARGET = "ac94716d3015cdc24e3c031adbca990d5aa88293f4dc4cd1c7e62d08744f9450"


def receipts(spec):
    """Both actions in one primary snapshot. Never query a Run token or ticket secret."""
    require(os.name=="posix" and not any(os.getenv(k) for k in
            ("MULTICA_AGENT_ID","MULTICA_TASK_ID","MULTICA_TOKEN","MULTICA_TASK_ENV_FILE")),
            "operator only")
    ws,project,issue,writer,reviewer=(uuid(spec[k]) for k in
        ("workspace_id","project_id","issue_id","writer","reviewer"))
    require(issue==role_window.FIRST_ISSUE,"wrong issue")
    rows=first_guard._query(f"""
BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SELECT coalesce(json_agg(json_build_object(
 'question',c->>'question','action',c->>'action','candidate',c->>'candidate',
 'execution',c->'executions'->>0,'scope',o.scope,'review',review.id,
 'reserved',t.used_at IS NULL AND t.epoch=o.epoch AND t.expires_at>clock_timestamp()
     AND t.issued_at<=clock_timestamp() AND t.version IS NOT NULL AND t.snapshot_sha IS NOT NULL,
 'task',t.task_id,'used',t.used_at,'committed',e.execution,'reported',w.task_id,
 'valid',o.intact AND NOT o.suspended AND o.boot=pg_postmaster_start_time()
   AND o.trigger_identity=release_guard.trigger_identity()
   AND release_guard.native_authority(c) AND release_guard.proof(o.scope)->>'valid'='true'
   AND c->>'auto_bound'='true' AND c->>'adapter'='external_effect'
   AND c->>'purpose'='episode_first_take' AND c->>'max_uses'='1'
   AND jsonb_array_length(c->'executions')=1 AND c->>'reviewer'='{reviewer}'
   AND (c->>'valid_from')::timestamptz<=clock_timestamp()
   AND (c->>'valid_until')::timestamptz=timestamptz '2027-01-03 03:41:00+00'
   AND (c->>'valid_until')::timestamptz>clock_timestamp()
   AND NOT EXISTS(SELECT FROM release_guard.fault WHERE issue_id=o.issue_id)
   AND NOT EXISTS(SELECT FROM release_guard.journal j WHERE j.scope=o.scope
       AND j.after_image->>'signals' IS NOT NULL AND release_guard.signal_pending(j))
   AND NOT EXISTS(SELECT FROM release_guard.ticket b WHERE b.scope=o.scope
       AND b.execution::text<>c->'executions'->>0)
   AND (t.execution IS NULL OR (t.scope=o.scope AND t.decision_id=c->>'decision_id'
       AND t.refs=ARRAY[review.id] AND t.previous='[]'::jsonb))
   AND (e.execution IS NULL OR (e.scope=o.scope AND e.action=c->>'action'
       AND e.actor->>'agent'='{writer}' AND e.actor->>'task'=t.task_id::text
       AND e.purpose=c->>'purpose' AND e.candidate=c->>'candidate'
       AND e.version=t.version AND e.decision_id=t.decision_id
       AND e.evidence->'references'=to_jsonb(t.refs)))
  )), '[]'::json)
FROM release_guard.origin o CROSS JOIN LATERAL (SELECT o.config AS c) cfg
LEFT JOIN release_guard.ticket t ON t.execution=(c->'executions'->>0)::uuid
LEFT JOIN release_guard.execution e ON e.execution=t.execution
LEFT JOIN release_guard.writer_report w ON w.execution=e.execution
LEFT JOIN LATERAL (
 SELECT (array_agg(r.id))[1] AS id FROM public.comment r JOIN public.agent_task_queue q ON q.id=r.source_task_id
 WHERE r.issue_id=o.issue_id AND r.workspace_id='{ws}' AND r.author_type='agent'
   AND r.author_id='{reviewer}' AND q.agent_id=r.author_id AND q.issue_id=r.issue_id AND q.status='completed'
   AND r.revision=1 AND r.type='comment' AND r.deleted_at IS NULL
   AND r.created_at BETWEEN q.started_at AND q.completed_at AND r.updated_at<=q.completed_at
   AND r.created_at>=(c->>'approved_at')::timestamptz
   AND r.content=('/note'||chr(10)||chr(10)||'QUALIFICATION-REVIEW/1 '||(c->>'review_digest'))
 HAVING count(*)=1
) review ON true
WHERE o.issue_id='{issue}' AND c->>'workspace'='{ws}' AND c->>'project'='{project}'
 AND c->>'agent'='{writer}' AND c->>'action' IN ('recording.claim','recording.produce')
 AND (c->'executions' ? '{first_pair.T001_CANDIDATES["recording.claim"][0]}'
   OR c->'executions' ? '{first_pair.T001_CANDIDATES["recording.produce"][0]}');
ROLLBACK;
""")
    require(isinstance(rows,list),"missing Guard snapshot")
    return rows


def check_phase(rows,run,stage,*,carry=False):
    # A claim is committed inside the debit callback, reported only after it returns.
    # Production is consumed by the worker after model loading, never before launch.
    expected={"preparing":("fresh","fresh"), "prepared":("reserved","fresh"),
              "debited":("committed","fresh"),
              "launch":("reported","fresh"), "complete":("reported","reported")}
    if carry:
        import t001_carry as old
        require(uuid(run)!=old.RUN,"old task cannot resume")
        expected={"launch":("reported","fresh"),"complete":("reported","reported"),
                  "reserved":("reported","reserved"),"spent":("reported","committed")}
    require(stage in expected and len(rows)==2,"missing or ambiguous T001 bindings")
    for action,state in zip(QUESTIONS,expected[stage],strict=True):
        row,=[r for r in rows if r["action"]==action]
        execution,candidate=first_pair.T001_CANDIDATES[action]
        require(row["question"]==QUESTIONS[action] and row["valid"] is True and uuid(row["review"])
                and row["execution"]==execution and row["candidate"]==candidate,
                "unverified T001 scope or review")
        if state=="reserved":
            require(row["task"]==uuid(run) and row.get("reserved") is True
                    and all(row[k] is None for k in ("used","committed","reported")),
                    "missing current claim reservation")
        elif state=="fresh":
            require(all(row[k] is None for k in ("task","used","committed","reported")),
                    "already issued; reconcile original execution")
        else:
            source=old.RUN if carry and action=="recording.claim" else uuid(run)
            require(row["task"]==source and row["used"] and row["committed"]==execution
                    and row["reported"]==(source if state=="reported" else None),
                    "different Run or unexpected spend phase")


@contextmanager
def observe(read,spec,run,window,dispatch,stage,*,carry=False):
    """Hold the original operator lock over just one observation and its readback."""
    from first_handoff import inputs
    require(digest(canonical(inputs(spec)))==TARGET,"different first-take release")
    coords=first_cast.dispatch_fields(spec,"T001_000_089",0,uuid(run),uuid(window))
    with role_window.claim_lock(wait=False):
        card=first_cast.current_project(spec,read)
        task,=read("issue","runs",spec["issue_id"],"--active")
        require(card["assignee_type"]=="agent" and card["assignee_id"]==spec["writer"]
                and card["status"]=="in_progress" and card["blocked_count"]==0
                and task["status"]=="running" and task["kind"]=="direct" and task["id"]==run
                and task["agent_id"]==spec["writer"] and task["runtime_id"]==spec["writer_runtime"]
                and task["workspace_id"]==spec["workspace_id"] and task["issue_id"]==spec["issue_id"]
                and not task.get("trigger_comment_id") and not task.get("restricted"),"inactive T001 writer")
        first_guard.confirm(spec,first_cast.attest(spec,read))
        comments=read("issue","comment","list",spec["issue_id"],"--full")
        if carry:
            import t001_carry as old
            old.verify_dispatch(spec,comments)
        note,=[r for r in comments if r["id"]==uuid(dispatch)]
        require(note["author_type"]=="agent" and note["author_id"]==spec["writer"]
                and note["source_task_id"]==run and note["issue_id"]==spec["issue_id"]
                and note["revision"]==1 and not note.get("deleted_at") and not note.get("restricted")
                and note["content"]=="/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(coords,sort_keys=True),
                "different T001 dispatch")
        values=first_window._coords(coords)
        # This first take has no preceding successful 179 returns. Never attest one here.
        current=first_window._resolve(read,values,lambda *_:False,first_guard.schedule_index,readonly=True)
        require(current["status"]=="observed" and current["window_id"]==window
                and current["grant"]==role_window.operation("grant",values),"inactive T001 window")
        rows=receipts(spec)
        if stage=="read":
            # The same pending ledger read occurs on either side of ticket
            # reservation and on either side of the writer's report.
            phases=("launch","reserved","spent","complete") if carry else ("preparing","prepared","debited","launch","complete")
            for current in phases:
                try:
                    check_phase(rows,run,current,carry=carry)
                    break
                except ValueError:
                    continue
            else:
                raise ValueError("unreconciled T001 read")
        else:
            check_phase(rows,run,stage,carry=carry)
        yield dict(coords=coords,dispatch=dispatch,stage=stage,receipts=rows)
