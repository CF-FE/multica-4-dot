-- One exact scope, never disclose sibling requests, project totals, reasons or credentials.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL ROLE release_guard_owner;
CREATE OR REPLACE FUNCTION release_guard.delegation_read(binding text, viewer uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT CASE
 WHEN r.request_id IS NULL AND NOT o.config ? 'delegation_id' THEN jsonb_build_object('state','none')
 WHEN r.frozen IS DISTINCT FROM o.config OR d.id IS NULL
   OR (o.config->>'delegation_id') IS DISTINCT FROM d.id::text
   OR d.workspace<>i.workspace_id OR (d.scope_kind<>'workspace' AND d.project<>i.project_id)
   OR (d.scope_kind='issue' AND d.issue<>i.id)
   THEN jsonb_build_object('state','UNKNOWN')
 ELSE jsonb_build_object('state','recorded','scope',binding,'scope_kind',d.scope_kind,
   'principal',d.principal,'delegate',d.delegate,'approver',r.approver,
   'revision',d.revision,'request_revision',r.revision,'request_id',r.request_id,
   'decision',r.status,'status',CASE WHEN d.revision<>r.revision AND d.status='active' THEN 'retired'
      WHEN d.status<>'active' THEN d.status WHEN d.expires_at<=now() THEN 'expired'
      WHEN d.valid_from>now() THEN 'not_started' WHEN NOT live.ok THEN 'unverified' ELSE 'active' END,
   'impact',CASE WHEN d.status='active' AND r.status='approve' AND d.revision=r.revision
      AND d.valid_from<=now() AND (d.until_revoked OR now()<d.expires_at) AND live.ok
      THEN 'writer_recheck_required' ELSE 'stop_and_reconcile' END)
 END
 FROM release_guard.origin o
 JOIN public.issue i ON i.id=o.issue_id AND i.workspace_id::text=o.config->>'workspace'
    AND i.project_id::text=o.config->>'project'
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id
    AND p.visibility='workspace' AND p.archived_at IS NULL
 LEFT JOIN release_guard.delegation_request r ON r.scope=o.scope
 LEFT JOIN release_guard.delegation d ON d.id=r.parent
 CROSS JOIN LATERAL (SELECT o.intact AND NOT o.suspended AND o.boot=pg_postmaster_start_time()
    AND o.trigger_identity=release_guard.trigger_identity()
    AND NOT EXISTS(SELECT FROM release_guard.fault WHERE issue_id=o.issue_id)
    AND EXISTS(SELECT FROM release_guard.delegate_identity a JOIN public.member m
      ON m.user_id=a.subject AND m.workspace_id=i.workspace_id
      WHERE a.actor=d.delegate AND a.workspace=i.workspace_id AND a.project=i.project_id
      AND a.active AND a.expires_at>now())
    AND EXISTS(SELECT FROM public.comment e JOIN public.member m
      ON m.user_id=d.principal AND m.workspace_id=i.workspace_id
      WHERE e.id=d.evidence AND e.issue_id=d.issue AND e.workspace_id=d.workspace
      AND e.revision=d.evidence_revision AND e.deleted_at IS NULL AND e.author_type='member'
      AND e.author_id=d.principal AND encode(sha256(convert_to(e.content,'UTF8')),'hex')=d.evidence_sha) AS ok) live
 WHERE o.scope=binding AND release_guard.can_read(binding,viewer,'connector')
 AND EXISTS(SELECT FROM public.member m WHERE m.workspace_id=i.workspace_id AND m.user_id=viewer)
$$;
REVOKE ALL ON FUNCTION release_guard.delegation_read(text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.delegation_read(text,uuid) TO release_guard_board;
COMMIT;
