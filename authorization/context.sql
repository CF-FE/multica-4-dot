\set ON_ERROR_STOP on
BEGIN;
SET LOCAL ROLE release_guard_owner;
-- No grant or quota is created by discovery. The installed service instance owns the DB connection.
CREATE OR REPLACE FUNCTION release_guard.context(token_digest text, task uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object('workspace',i.workspace_id,'project',i.project_id,'agent',q.agent_id,
       'issue',i.id,'task',q.id)
 FROM public.task_token t JOIN public.agent_task_queue q ON q.id=t.task_id AND q.agent_id=t.agent_id
 JOIN public.issue i ON i.id=q.issue_id AND i.workspace_id=t.workspace_id
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id
 JOIN public.agent a ON a.id=q.agent_id AND a.workspace_id=i.workspace_id AND a.archived_at IS NULL
 JOIN public.member m ON m.workspace_id=i.workspace_id AND m.user_id=t.user_id
 WHERE t.token_hash=token_digest AND q.id=task AND t.expires_at>clock_timestamp()
   AND q.status='running' AND q.started_at<=clock_timestamp() AND q.completed_at IS NULL
   AND i.status='in_progress' AND i.assignee_type='agent' AND i.assignee_id=q.agent_id
   AND p.archived_at IS NULL AND p.visibility='workspace' AND NOT pg_is_in_recovery()
$$;
REVOKE ALL ON FUNCTION release_guard.context(text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.context(text,uuid) TO release_guard_reader;
COMMIT;
