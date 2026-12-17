-- Maintenance only: replay hashes once. Never needed by an ordinary read or check.
WITH chain AS (
 SELECT *,lag(after_image) OVER (PARTITION BY scope,comment_id ORDER BY seq) AS expected
 FROM release_guard.journal
), latest AS (
 SELECT DISTINCT ON (scope,comment_id) scope,comment_id,after_image
 FROM chain ORDER BY scope,comment_id,seq DESC
), actual AS (
 SELECT o.scope,c.id AS comment_id,release_guard.image(c,o.config) AS current_image
 FROM release_guard.origin o JOIN public.comment c ON c.issue_id=o.issue_id
), drift AS (
 SELECT scope FROM actual FULL JOIN latest USING (scope,comment_id)
 WHERE current_image IS DISTINCT FROM after_image
), audit AS (
 SELECT o.scope,o.rows,o.roots,o.changes,
  NOT o.suspended AND o.boot=pg_postmaster_start_time()
    AND o.trigger_identity=release_guard.trigger_identity()
    AND (SELECT count(*)=4 FROM pg_trigger WHERE tgrelid='public.comment'::regclass AND tgenabled='A'
     AND tgname IN ('release_guard_add','release_guard_edit','release_guard_drop','release_guard_reset')) AS enabled,
  o.intact AND NOT EXISTS(SELECT FROM release_guard.fault f WHERE f.issue_id=o.issue_id)
    AND NOT EXISTS(SELECT FROM drift d WHERE d.scope=o.scope)
    AND NOT EXISTS(SELECT FROM chain j WHERE j.scope=o.scope AND prior IS DISTINCT FROM expected)
    AND o.rows=(SELECT count(*) FROM actual u WHERE u.scope=o.scope)
    AND o.roots=(SELECT count(*) FROM actual u WHERE u.scope=o.scope AND current_image->>'parent' IS NULL)
    AND o.changes=(SELECT count(*) FROM chain j WHERE j.scope=o.scope AND event<>'baseline')
    AND o.baseline_sha256=(SELECT encode(sha256(convert_to(coalesce(jsonb_agg(after_image ORDER BY comment_id)::text,'[]'),'UTF8')),'hex')
      FROM chain j WHERE j.scope=o.scope AND event='baseline')
    AND NOT EXISTS(SELECT FROM release_guard.ticket t LEFT JOIN release_guard.execution e USING(execution)
      WHERE t.scope=o.scope AND ((t.used_at IS NULL)<>(e.execution IS NULL) OR t.version<>e.version))
    AND NOT has_table_privilege('release_guard_reader','public.comment','SELECT')
    AND NOT has_table_privilege('release_guard_reader','release_guard.execution','INSERT')
    AND has_function_privilege('release_guard_reader','release_guard.snapshot(text,uuid,text,uuid[])','EXECUTE')
    AND NOT EXISTS(SELECT FROM pg_roles WHERE rolname IN ('release_guard_owner','release_guard_reader')
        AND (rolsuper OR rolcreaterole OR rolcreatedb OR rolbypassrls OR rolreplication
             OR (rolname='release_guard_owner' AND rolcanlogin))) AS consistent,
  (SELECT count(*) FROM release_guard.execution e WHERE e.scope=o.scope) AS registered
 FROM release_guard.origin o
)
SELECT json_agg(audit ORDER BY scope) FROM audit;
