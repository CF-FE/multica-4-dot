\set ON_ERROR_STOP on
BEGIN;
SET LOCAL ROLE release_guard_owner;
CREATE TABLE IF NOT EXISTS release_guard.writer_report(
 execution uuid PRIMARY KEY REFERENCES release_guard.execution(execution),
 task_id uuid NOT NULL, reported_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
-- Self-report only. Does not grant, refund, retry, or certify an external result.
CREATE OR REPLACE FUNCTION release_guard.report(token_digest text, task uuid, binding text, execution_id uuid)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE s jsonb;
BEGIN
 s:=release_guard.snapshot(token_digest,task,binding,'{}');
 IF s#>>'{origin,config,adapter}' IS DISTINCT FROM 'external_effect'
    OR NOT EXISTS (SELECT FROM release_guard.execution e WHERE e.scope=binding AND e.execution=execution_id
                    AND e.actor->>'task'=task::text)
 THEN RETURN NULL; END IF;
 INSERT INTO release_guard.writer_report(execution,task_id) VALUES(execution_id,task) ON CONFLICT DO NOTHING;
 RETURN jsonb_build_object('execution',execution_id,'status','writer_returned');
END $$;
REVOKE ALL ON FUNCTION release_guard.report(text,uuid,text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.report(text,uuid,text,uuid) TO release_guard_reader;
GRANT SELECT (execution) ON release_guard.writer_report TO release_guard_board;
COMMIT;
