"""Release operator only. Verify a freeze against the primary ledger, never a candidate file."""
import json
import os
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from first_episode import canonical, digest, require, uuid


def primary(workspace, project, issue, action, execution):
    """Only UUIDs and enumerated actions cross the read-only administrative boundary."""
    require(os.name == "posix" and not any(os.getenv(k) for k in
            ("MULTICA_TASK_ID","MULTICA_TOKEN","MULTICA_TASK_ENV_FILE")), "operator only")
    require(action == "artifact.freeze", "unknown Guard action")
    ws, pid, iid, op = map(uuid, (workspace, project, issue, execution))
    sql = f"""
BEGIN READ ONLY;
SET LOCAL statement_timeout='4s';
SELECT json_build_object(
 'scope',o.scope,'execution',e.execution,'task',t.task_id,'approval',o.config->>'authorization_source',
 'review',t.refs[1],'writer',e.actor->>'agent','candidate',e.candidate,'purpose',e.purpose,
 'reported',w.task_id=t.task_id,'committed',t.used_at IS NOT NULL AND e.actor->>'task'=t.task_id::text
   AND e.decision_id=t.decision_id AND e.version=t.version AND e.evidence->'references'=to_jsonb(t.refs)
   AND cardinality(t.refs)=1,
 'current',o.intact AND NOT o.suspended AND o.boot=pg_postmaster_start_time()
   AND o.trigger_identity=release_guard.trigger_identity()
   AND release_guard.native_authority(o.config) AND release_guard.proof(o.scope)->>'valid'='true'
   AND o.config->>'auto_bound'='true' AND o.config->'executions' ? e.execution::text
   AND o.config->>'action'=e.action AND o.config->>'purpose'=e.purpose
   AND (o.config->>'valid_from')::timestamptz<=clock_timestamp()
   AND ((o.config->>'valid_until') IS NULL OR (o.config->>'valid_until')::timestamptz>clock_timestamp())
   AND e.candidate=o.config->>'candidate' AND o.config->>'agent'=e.actor->>'agent'
   AND NOT EXISTS (SELECT FROM release_guard.fault WHERE issue_id=o.issue_id)
   AND NOT EXISTS (SELECT FROM release_guard.journal j WHERE j.scope=o.scope
                   AND j.after_image->>'signals' IS NOT NULL AND release_guard.signal_pending(j))
   AND EXISTS (SELECT FROM public.comment c JOIN public.agent_task_queue q ON q.id=c.source_task_id
               WHERE c.id=t.refs[1] AND c.issue_id=o.issue_id AND c.workspace_id='{ws}'
               AND q.issue_id=c.issue_id AND q.agent_id=c.author_id AND q.status='completed'
               AND q.started_at<=c.created_at AND q.completed_at>=c.updated_at
               AND c.created_at>=(o.config->>'approved_at')::timestamptz
               AND c.revision=1 AND c.deleted_at IS NULL AND c.author_type='agent'
               AND c.author_id::text=o.config->>'reviewer'
               AND c.content=('/note'||chr(10)||chr(10)||'QUALIFICATION-REVIEW/1 '||(o.config->>'review_digest'))))
FROM release_guard.execution e JOIN release_guard.origin o USING(scope)
JOIN release_guard.ticket t ON t.scope=e.scope AND t.execution=e.execution
LEFT JOIN release_guard.writer_report w ON w.execution=e.execution
WHERE o.config->>'workspace'='{ws}' AND o.config->>'project'='{pid}' AND o.issue_id='{iid}'
 AND e.action='{action}' AND e.execution='{op}';
ROLLBACK;
"""
    return _query(sql)


def recording_inventory(spec):
    """Observed records only. Does not resolve an actor, issue a ticket or promise capacity."""
    require(os.name == "posix" and not any(os.getenv(k) for k in
            ("MULTICA_TASK_ID","MULTICA_TOKEN","MULTICA_TASK_ENV_FILE")), "operator only")
    ws, project, issue, agent = (uuid(spec[k]) for k in ("workspace_id","project_id","issue_id","writer"))
    return _query(f"""
BEGIN READ ONLY;
SET LOCAL statement_timeout='4s';
WITH binding AS (
 SELECT o.scope,o.config->>'action' AS action FROM release_guard.origin o
 WHERE o.issue_id='{issue}' AND o.config->>'workspace'='{ws}' AND o.config->>'project'='{project}'
   AND o.config->>'agent'='{agent}'
   AND o.config->>'action' IN ('recording.claim','recording.produce','recording.rework')
)
SELECT json_build_object(
 'claim',(SELECT count(*) FROM binding WHERE action='recording.claim'),
 'produce',(SELECT count(*) FROM binding WHERE action='recording.produce'),
 'rework',(SELECT count(*) FROM binding WHERE action='recording.rework'),
 'issue_tickets',(SELECT count(*) FROM release_guard.ticket JOIN release_guard.origin USING(scope)
                  WHERE origin.issue_id='{issue}'),
 'issue_used',(SELECT count(*) FROM release_guard.execution JOIN release_guard.origin USING(scope)
               WHERE origin.issue_id='{issue}'),
 'faults',(SELECT count(*) FROM release_guard.fault WHERE issue_id='{issue}'));
ROLLBACK;
""")


def freeze_events(spec):
    """Only expose exact unresolved evidence pointers. Never pre-label an intent or post a note."""
    require(os.name=="posix" and not any(os.getenv(k) for k in
            ("MULTICA_TASK_ID","MULTICA_TOKEN","MULTICA_TASK_ENV_FILE")), "operator only")
    ws, project, issue, op = (uuid(spec[k]) for k in
                            ("workspace_id","project_id","freeze_issue","freeze_execution"))
    result=_query(f"""
BEGIN READ ONLY;
SET LOCAL statement_timeout='6s';
SELECT json_build_object('scope',o.scope,'execution',e.execution,
 'pending',COALESCE((SELECT json_agg(json_build_object(
    'seq',j.seq,'comment',j.comment_id,'sha256',j.after_image->>'sha',
    'event',j.event,'explicit_stop',j.after_image ? 'stop_kind') ORDER BY j.seq)
   FROM release_guard.journal j WHERE j.scope=o.scope AND j.after_image->>'signals' IS NOT NULL
    AND release_guard.signal_pending(j)), '[]'::json))
FROM release_guard.origin o JOIN release_guard.execution e USING(scope)
WHERE o.issue_id='{issue}' AND o.config->>'workspace'='{ws}' AND o.config->>'project'='{project}'
AND e.execution='{op}' AND e.action='artifact.freeze' AND e.purpose='internal_script_freeze';
ROLLBACK;
""")
    require(result and result["execution"]==op and isinstance(result["pending"],list),"unknown freeze")
    return result


def recording_history(spec, execution):
    """Former Run no longer active? Check its exact historical ID, without a token or a new Run."""
    require(os.name=="posix" and not any(os.getenv(k) for k in
            ("MULTICA_AGENT_ID","MULTICA_TASK_ID","MULTICA_TOKEN","MULTICA_TASK_ENV_FILE")), "operator only")
    ws,project,issue,writer,op=map(uuid,(spec["workspace_id"],spec["project_id"],
                                         spec["issue_id"],spec["writer"],execution))
    rows=_query(f"""
BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
SELECT coalesce(json_agg(json_build_object('scope',o.scope,'action',o.config->>'action',
    'execution','{op}','task',t.task_id,'issued',t.issued_at,'used',t.used_at,
    'committed',e.execution IS NOT NULL,'reported',r.execution IS NOT NULL)), '[]'::json)
FROM release_guard.origin o
LEFT JOIN release_guard.ticket t ON t.scope=o.scope AND t.execution='{op}'
LEFT JOIN release_guard.execution e ON e.scope=o.scope AND e.execution='{op}'
LEFT JOIN release_guard.writer_report r ON r.execution=e.execution AND r.task_id=t.task_id
WHERE o.issue_id='{issue}' AND o.config->>'workspace'='{ws}' AND o.config->>'project'='{project}'
  AND o.config->>'agent'='{writer}' AND o.config->>'action' IN
      ('recording.claim','recording.produce','recording.rework')
  AND o.config->'executions' ? '{op}';
ROLLBACK;
""")
    require(isinstance(rows,list),"unknown original operation")
    result=dict(status="unconfirmed",execution=op,execution_permitted=False,retry_permitted=False)
    if len(rows)==1:
        row,=rows
        require(row["execution"]==op,"wrong execution")
        result["receipt"]=row
        if row["committed"] and row["used"] and row["issued"] and row["task"]:
            result["status"]="reported" if row["reported"] else "spent_pending_report"
    return result


def schedule_index(spec):
    """Operator-only aggregate for CLI projections omitting progress events. No comment bodies leave SQL."""
    import role_window
    require(os.name=="posix" and not any(os.getenv(k) for k in
            ("MULTICA_TASK_ID","MULTICA_TOKEN","MULTICA_TASK_ENV_FILE","MULTICA_AGENT_ID")), "operator only")
    ws,project=uuid(spec["workspace_id"]),uuid(spec["project_id"])
    issue,root=uuid(role_window.SCHEDULE),uuid(role_window.ROOT)
    return _query(f"""
BEGIN READ ONLY;
SET LOCAL statement_timeout='5s';
WITH RECURSIVE t AS (
 SELECT c.id,c.parent_id,c.type,c.content,c.deleted_at,c.revision FROM public.comment c
 JOIN public.issue i ON i.id=c.issue_id AND i.project_id='{project}' AND i.workspace_id='{ws}'
 WHERE c.id='{root}' AND c.parent_id IS NULL AND c.issue_id='{issue}' AND c.workspace_id='{ws}'
 UNION ALL
 SELECT c.id,c.parent_id,c.type,c.content,c.deleted_at,c.revision FROM public.comment c JOIN t ON c.parent_id=t.id
 WHERE c.issue_id='{issue}' AND c.workspace_id='{ws}'
)
SELECT json_build_object('total',count(*),'progress',count(*) FILTER(WHERE type='progress_update'),
 'unsafe',count(*) FILTER(WHERE deleted_at IS NOT NULL OR type IS NULL OR content IS NULL
     OR (type='progress_update' AND (strpos(content,'FANREN-GPU-WINDOW-V1')>0
                                    OR strpos(content,'FANREN-179-PLAN-FAILED/1')>0))),
 'visible_sha256',encode(sha256(convert_to(string_agg(id::text||':'||coalesce(parent_id::text,'')||
     ':'||revision::text||':'||encode(sha256(convert_to(content,'UTF8')),'hex'),',' ORDER BY id)
     FILTER(WHERE type<>'progress_update'),'UTF8')),'hex')) FROM t;
ROLLBACK;
""")


def _query(sql):
    raw = subprocess.check_output(["ssh","-oBatchMode=yes","-oStrictHostKeyChecking=yes",
        "-oConnectTimeout=6","tencent","sudo -n docker exec -i multica-postgres-1 "
        "psql -XqAt -U multica -v ON_ERROR_STOP=1 multica"],input=sql.encode(),timeout=18)
    return json.loads(raw) if raw.strip() else None


def confirm(spec, posted):
    op = uuid(spec["freeze_execution"])
    row = primary(spec["workspace_id"],spec["project_id"],spec["freeze_issue"],"artifact.freeze",op)
    require(row and row["current"] is True and row["committed"] is True and row["reported"] is True
            and row["execution"] == op and row["candidate"] == digest(canonical([op]))
            and row["purpose"] == "internal_script_freeze"
            and row["approval"] == uuid(spec["freeze_approval"])
            and row["scope"] == "native_"+row["approval"].replace("-","")
            and row["review"] == uuid(spec["freeze_review"])
            and row["writer"] == spec["lead"] and row["task"] == uuid(posted["source_task_id"]),
            "missing, stale or mismatched Guard freeze receipt; reconcile original operation")
