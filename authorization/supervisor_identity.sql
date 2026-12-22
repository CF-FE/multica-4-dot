\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='1500ms';
GRANT SELECT (runtime_id) ON public.agent_task_queue, public.agent TO release_guard_owner;
SET LOCAL ROLE release_guard_owner;
CREATE OR REPLACE FUNCTION release_guard.supervisor_identity(token_digest text, task uuid, requested_role text)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object('workspace',i.workspace_id,'project',i.project_id,'issue',i.id,
    'agent',q.agent_id,'runtime',q.runtime_id,'task',q.id,'role',requested_role,
    'expires',floor(extract(epoch FROM least(t.expires_at,statement_timestamp()+interval '45 seconds',
                                             timestamptz '2027-01-03 03:41:00+00')))::bigint)
 FROM public.task_token t JOIN public.agent_task_queue q ON q.id=t.task_id AND q.agent_id=t.agent_id
 JOIN public.issue i ON i.id=q.issue_id AND i.workspace_id=t.workspace_id
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id
 JOIN public.agent a ON a.id=q.agent_id AND a.workspace_id=i.workspace_id AND a.archived_at IS NULL
 JOIN public.member m ON m.workspace_id=i.workspace_id AND m.user_id=t.user_id
 WHERE t.token_hash=token_digest AND q.id=task AND t.expires_at>statement_timestamp()
   AND q.status='running' AND q.started_at<=statement_timestamp() AND q.completed_at IS NULL
   AND i.workspace_id='e25be43b-82b6-419d-9085-bb5c5700b1af'
   AND i.project_id='be3d81b3-9bbd-4b58-98f6-6180911cea96'
   AND i.id='01a29102-9ef6-7976-830f-79c2f0d475af'
   AND q.runtime_id=a.runtime_id AND a.runtime_id='43bd3542-b1bb-4ddf-811d-d685585d7c38'
   AND ((requested_role='writer' AND q.agent_id='5e95d31e-f625-4197-be12-71920608e4ed'
         AND i.status='in_progress' AND i.assignee_type='agent' AND i.assignee_id=q.agent_id)
     OR (requested_role='reader' AND q.agent_id='3ecb3d77-80eb-41f6-9e0f-ca80e67fdf66'
         AND i.status IN ('backlog','in_progress')))
   AND statement_timestamp()<timestamptz '2027-01-03 03:41:00+00'
   AND p.archived_at IS NULL AND p.visibility='workspace' AND NOT pg_is_in_recovery()
$$;
REVOKE ALL ON FUNCTION release_guard.supervisor_identity(text,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.supervisor_identity(text,uuid,text) TO release_guard_reader;
COMMIT;
