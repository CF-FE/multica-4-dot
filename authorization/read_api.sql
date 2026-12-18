\set ON_ERROR_STOP on
BEGIN;
GRANT release_guard_board TO release_guard_reader WITH INHERIT FALSE, SET TRUE;
SET LOCAL ROLE release_guard_owner;
CREATE TABLE IF NOT EXISTS release_guard.viewer_acl (
 scope text NOT NULL REFERENCES release_guard.origin(scope),
 channel text NOT NULL CHECK(channel IN ('board','connector')),
 viewer uuid NOT NULL, workspace_id uuid NOT NULL, project_id uuid NOT NULL, issue_id uuid NOT NULL,
 PRIMARY KEY(scope,channel,viewer)
);
DELETE FROM release_guard.viewer_acl;
INSERT INTO release_guard.viewer_acl
SELECT x.scope,channel,viewer,x.workspace_id,x.project_id,x.issue_id
FROM jsonb_to_recordset(:'readers'::jsonb) AS x(scope text,workspace_id uuid,project_id uuid,issue_id uuid,board uuid[],connector uuid[])
CROSS JOIN LATERAL (VALUES ('board',x.board),('connector',x.connector)) AS c(channel,users)
CROSS JOIN LATERAL unnest(users) AS u(viewer);
CREATE OR REPLACE FUNCTION release_guard.can_read(target text, actor uuid, channel_name text)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM release_guard.viewer_acl a JOIN release_guard.origin o USING(scope)
   WHERE a.scope=target AND a.viewer=actor AND a.channel=channel_name
     AND (a.workspace_id,a.project_id,a.issue_id)=((o.config->>'workspace')::uuid,(o.config->>'project')::uuid,o.issue_id))
$$;
REVOKE ALL ON FUNCTION release_guard.can_read(text,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.can_read(text,uuid,text) TO release_guard_board;
CREATE OR REPLACE FUNCTION release_guard.read_flags(binding text, viewer uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object(
   'attestation_present', EXISTS(SELECT FROM release_guard.attestation t
      WHERE (t.scope,t.epoch,t.challenge,t.changes)=(o.scope,o.epoch,o.challenge,o.changes)),
   'signal_present', EXISTS(SELECT FROM release_guard.journal j
      WHERE j.scope=o.scope AND j.after_image->>'signals' IS NOT NULL AND release_guard.signal_pending(j)))
 FROM release_guard.origin o
 JOIN public.issue i ON i.id=o.issue_id AND i.workspace_id=(o.config->>'workspace')::uuid
      AND i.project_id=(o.config->>'project')::uuid
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id AND p.archived_at IS NULL
 JOIN public.member m ON m.workspace_id=i.workspace_id AND m.user_id=viewer
 WHERE release_guard.can_read(binding,viewer,'connector') AND p.visibility='workspace'
   AND o.scope=binding
$$;
REVOKE ALL ON FUNCTION release_guard.read_flags(text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.read_flags(text,uuid) TO release_guard_board;
COMMIT;
