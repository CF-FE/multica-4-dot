-- Execute before stopping capture or migrating. Stop HTTP first, drain and reconcile executions.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='2s';
UPDATE release_guard.origin SET suspended=true,epoch=gen_random_uuid(),challenge=gen_random_uuid();
COMMIT;
