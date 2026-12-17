-- Run only after a stopped-writer rehearsal, full audit and receipt reconciliation.
-- No supported path for waiving a missing event or a changed trigger identity.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='2s';
LOCK TABLE public.comment IN SHARE ROW EXCLUSIVE MODE;
DO $$
BEGIN
 IF EXISTS(SELECT FROM release_guard.fault) OR EXISTS(SELECT FROM release_guard.origin
     WHERE NOT intact OR NOT suspended OR trigger_identity IS DISTINCT FROM release_guard.trigger_identity())
 OR (SELECT count(*) FROM pg_trigger WHERE tgrelid='public.comment'::regclass AND tgenabled='A'
   AND tgname IN ('release_guard_add','release_guard_edit','release_guard_drop','release_guard_reset'))<>4
 THEN RAISE EXCEPTION 'Guard continuity unverified; keep disabled'; END IF;
 UPDATE release_guard.origin SET boot=pg_postmaster_start_time(),epoch=gen_random_uuid(),
     challenge=gen_random_uuid(),suspended=false;
END $$;
COMMIT;
