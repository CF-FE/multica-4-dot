\set ON_ERROR_STOP on
BEGIN;
GRANT release_guard_board TO release_guard_reader WITH INHERIT FALSE, SET TRUE;
SET LOCAL ROLE release_guard_owner;
CREATE FUNCTION release_guard.read_flags(binding text, viewer uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object(
   'attestation_present', EXISTS(SELECT FROM release_guard.attestation t
      WHERE (t.scope,t.epoch,t.challenge,t.changes)=(o.scope,o.epoch,o.challenge,o.changes)),
   'signal_present', EXISTS(SELECT FROM release_guard.journal j
      WHERE j.scope=o.scope AND j.after_image->>'signals' IS NOT NULL))
 FROM release_guard.origin o
 JOIN public.issue i ON i.id=o.issue_id AND i.workspace_id=(o.config->>'workspace')::uuid
      AND i.project_id=(o.config->>'project')::uuid
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id AND p.archived_at IS NULL
 JOIN public.member m ON m.workspace_id=i.workspace_id AND m.user_id=viewer
 WHERE viewer='eca63181-1450-4c18-8e4f-038d0012b973' AND p.visibility='workspace'
   AND o.scope=binding AND binding='fanren.p023'
$$;
REVOKE ALL ON FUNCTION release_guard.read_flags(text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.read_flags(text,uuid) TO release_guard_board;
COMMIT;
