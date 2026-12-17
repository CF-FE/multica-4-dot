-- Only column access for the fixed, read-only operator projection. No login or ticket secrets.
\set ON_ERROR_STOP on
BEGIN;
CREATE ROLE release_guard_board NOLOGIN NOINHERIT;
GRANT USAGE ON SCHEMA public,release_guard TO release_guard_board;
GRANT SELECT (id,workspace_id,project_id) ON public.issue TO release_guard_board;
GRANT SELECT (id,workspace_id,visibility,archived_at) ON public.project TO release_guard_board;
GRANT SELECT (user_id,workspace_id) ON public.member TO release_guard_board;
GRANT SELECT (scope,issue_id,started,suspended,intact,boot,trigger_identity,config,epoch) ON release_guard.origin TO release_guard_board;
GRANT SELECT (issue_id) ON release_guard.fault TO release_guard_board;
GRANT SELECT (scope,execution,issued_at,used_at,expires_at,epoch) ON release_guard.ticket TO release_guard_board;
GRANT SELECT (scope,execution,committed_at,decision_id) ON release_guard.execution TO release_guard_board;
GRANT EXECUTE ON FUNCTION release_guard.trigger_identity() TO release_guard_board;
COMMIT;
