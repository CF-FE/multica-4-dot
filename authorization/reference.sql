\set ON_ERROR_STOP on
BEGIN;
SET LOCAL ROLE release_guard_owner;
CREATE OR REPLACE FUNCTION release_guard.reference(binding text, anchor uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog SET timezone='UTC' AS $$
 SELECT jsonb_build_object(
   'sequence',o.changes,'observed_at',statement_timestamp(),
   'revision',c.revision,'source_sha256',encode(sha256(convert_to(c.content,'UTF8')),'hex'),
   'workspace_id',i.workspace_id,'project_id',i.project_id,'issue_id',i.id,
   'agent_id',o.config->>'agent','purpose',o.config->>'purpose','action',o.config->>'action',
   'candidate',o.config->>'candidate','max_uses',o.config->'max_uses',
   'state', CASE
     WHEN o.suspended OR NOT o.intact OR o.boot<>pg_postmaster_start_time()
       OR o.trigger_identity<>release_guard.trigger_identity()
       OR EXISTS(SELECT FROM release_guard.fault f WHERE f.issue_id=i.id) THEN 'unknown'
     WHEN p.lead_type IS DISTINCT FROM 'agent' OR p.lead_id IS DISTINCT FROM (o.config->>'agent')::uuid
       OR i.assignee_type IS DISTINCT FROM 'agent' OR i.assignee_id IS DISTINCT FROM (o.config->>'agent')::uuid
       OR EXISTS(SELECT FROM release_guard.journal j WHERE j.scope=o.scope AND j.after_image->>'signals' IS NOT NULL AND release_guard.signal_pending(j))
       OR EXISTS(SELECT FROM jsonb_each(o.config->'anchors') a
          WHERE NOT EXISTS (SELECT FROM public.comment n WHERE n.id=a.key::uuid AND n.issue_id=i.id
           AND n.workspace_id=i.workspace_id AND n.author_type=a.value->>0 AND n.author_id=(a.value->>1)::uuid
           AND n.deleted_at IS NULL AND n.revision=1 AND encode(sha256(convert_to(n.content,'UTF8')),'hex')=a.value->>2))
        THEN 'blocked'
     ELSE 'review_required' END,
   'executions',coalesce((SELECT jsonb_agg(jsonb_build_object('execution_id',e.execution,
      'status','registered','registered_at',e.committed_at) ORDER BY e.committed_at,e.execution)
      FROM release_guard.execution e WHERE e.scope=o.scope AND e.decision_id=o.config->>'decision_id'),'[]'::jsonb))
 FROM release_guard.origin o JOIN public.issue i ON i.id=o.issue_id
   AND i.project_id=(o.config->>'project')::uuid AND i.workspace_id=(o.config->>'workspace')::uuid
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id AND p.visibility='workspace'
   AND p.archived_at IS NULL
 LEFT JOIN public.comment c ON c.id=anchor AND c.issue_id=i.id AND c.workspace_id=i.workspace_id
 WHERE o.scope=binding AND o.config->'anchors'->(anchor::text)->>0='member'
$$;
REVOKE ALL ON FUNCTION release_guard.reference(text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.reference(text,uuid) TO release_guard_reader;
COMMIT;
