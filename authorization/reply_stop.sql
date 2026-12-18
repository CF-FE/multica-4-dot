BEGIN;
-- Install inside the source upgrade transaction. No replay of baseline comments.
SET LOCAL ROLE release_guard_owner;
DO $install$
BEGIN
 IF to_regprocedure('release_guard.image_base(public.comment,jsonb)') IS NULL THEN
   ALTER FUNCTION release_guard.image(public.comment,jsonb) RENAME TO image_base;
 END IF;
END $install$;

-- The authoritative event is the original member reply, not a second API write.
-- Only a direct reply to the native request or its approval narrows a stop.
-- Existing agent safety stops and unresolved objections retain their original hold.
CREATE OR REPLACE FUNCTION release_guard.image(c public.comment, cfg jsonb) RETURNS jsonb
LANGUAGE plpgsql STABLE SET search_path=pg_catalog AS $$
DECLARE
 result jsonb := release_guard.image_base(c,cfg);
 meaning text;
 target text;
BEGIN
 IF c.author_type <> 'member' OR c.type <> 'comment' OR c.parent_id IS NULL
    OR c.deleted_at IS NOT NULL OR cfg->>'auto_bound' IS DISTINCT FROM 'true'
    OR octet_length(c.content)>6000 THEN RETURN result; END IF;
 meaning := release_guard.native_answer(c.content,'stop',NULL);
 IF meaning NOT IN ('pause','revoke') THEN RETURN result; END IF;
 -- Scope and author are resolved from the frozen anchors, never from a supplied ID.
 SELECT min(o.scope) INTO target FROM release_guard.origin o
 JOIN release_guard.sources s ON s.scope=o.scope AND s.authority='multica'
 JOIN public.member m ON m.workspace_id=c.workspace_id AND m.user_id=c.author_id
 WHERE o.issue_id=c.issue_id AND o.config->>'workspace'=c.workspace_id::text
   AND o.config->>'auto_bound'='true' AND o.config->>'approver'=c.author_id::text
   AND o.config->>'membership'=m.id::text AND m.role IN ('owner','admin')
   AND c.created_at>=(o.config->>'approved_at')::timestamptz
   AND (s.source_id=c.parent_id OR o.config->>'question'=c.parent_id::text)
 GROUP BY o.issue_id HAVING count(*)=1;
 IF target IS NULL THEN
    IF NOT ((cfg->'revokers') ? ('member:'||c.author_id::text)) THEN RETURN result; END IF;
    RETURN result || jsonb_build_object('signals',jsonb_build_array('all'));
 END IF;
 IF target<>cfg->>'id' THEN RETURN result || '{"signals":null}'::jsonb; END IF;
 RETURN result || jsonb_build_object('signals',jsonb_build_array('all'),'stop_kind',meaning);
END $$;
REVOKE ALL ON FUNCTION release_guard.image(public.comment,jsonb) FROM PUBLIC;

-- The journal sequence is the receipt. Edits and deletion never resurrect an old grant.
CREATE OR REPLACE FUNCTION release_guard.stop_receipt(token_digest text,task uuid,answer_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 WITH active AS MATERIALIZED (SELECT release_guard.context(token_digest,task) AS ctx),
 hit AS (
   SELECT o.scope,j.after_image->>'stop_kind' AS label
   FROM active JOIN release_guard.origin o ON o.issue_id=(ctx->>'issue')::uuid
   JOIN release_guard.journal j ON j.scope=o.scope AND j.comment_id=answer_id
   WHERE o.config->>'agent'=ctx->>'agent' AND o.config->>'project'=ctx->>'project'
     AND j.event IN ('INSERT','UPDATE') AND j.after_image->>'stop_kind' IN ('pause','revoke')
   ORDER BY (j.after_image->>'stop_kind'='revoke') DESC,j.seq LIMIT 1
 )
 SELECT jsonb_build_object('scope',h.scope,'execution_authorized',false,
    'status',CASE WHEN h.label='revoke' THEN 'revoked' ELSE 'paused' END,
    'receipt',(SELECT min(seq) FROM release_guard.journal j WHERE j.scope=h.scope
         AND j.after_image->>'signals' IS NOT NULL AND j.after_image->>'stop_kind'=h.label),
    'committed',(SELECT count(*) FROM release_guard.execution e WHERE e.scope=h.scope))
 FROM hit h
$$;
REVOKE ALL ON FUNCTION release_guard.stop_receipt(text,uuid,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.stop_receipt(text,uuid,uuid) TO release_guard_reader;

COMMIT;
