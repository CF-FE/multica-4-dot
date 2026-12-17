-- Executed only after native visibility checks. No raw notes, tokens, credentials or digests.
BEGIN READ ONLY;
SET LOCAL ROLE release_guard_board;
SET LOCAL statement_timeout='3s';
WITH scopes AS MATERIALIZED (
 SELECT release_guard.source_info(o.scope) AS src,o.scope,o.issue_id,o.started,o.suspended,o.intact AND
   o.boot=pg_postmaster_start_time() AND o.trigger_identity=release_guard.trigger_identity()
   AND NOT EXISTS(SELECT FROM release_guard.fault f WHERE f.issue_id=o.issue_id) AS sound,
   o.config->>'adapter' AS adapter,o.config->>'level' AS level,o.config->>'action' AS action,o.config->>'purpose' AS purpose,
   o.config->>'project' AS project,o.config->>'workspace' AS workspace,o.epoch,
   (o.config->>'max_uses')::int-(SELECT count(*) FROM release_guard.execution e WHERE e.scope=o.scope
       AND e.decision_id=o.config->>'decision_id') AS remaining
 FROM release_guard.origin o
 JOIN public.issue i ON i.id=o.issue_id AND i.workspace_id=(o.config->>'workspace')::uuid
      AND i.project_id=(o.config->>'project')::uuid
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id AND p.archived_at IS NULL
 JOIN public.member m ON m.workspace_id=i.workspace_id AND m.user_id=:'viewer'::uuid
 WHERE release_guard.can_read(o.scope,:'viewer'::uuid,:'channel') AND p.visibility='workspace' AND o.scope=ANY(string_to_array(:'scopes',','))
), events AS (
 SELECT o.scope,'baseline' AS kind, o.started AS at,NULL::uuid AS execution,
    CASE WHEN suspended THEN 'suspended' WHEN sound THEN 'active' ELSE 'blocked' END AS status,
    CASE WHEN NOT sound THEN '变更连续性未核实' WHEN suspended THEN '暂停中' ELSE '覆盖起点，不表示已取得授权' END AS reason
 FROM scopes o
 UNION ALL
 SELECT o.scope,'ticket',t.issued_at,t.execution,
   CASE WHEN t.used_at IS NOT NULL THEN
     CASE WHEN EXISTS(SELECT FROM release_guard.execution x WHERE x.scope=t.scope AND x.execution=t.execution)
       THEN 'consumed' ELSE 'unknown' END WHEN o.suspended OR NOT o.sound OR t.epoch<>o.epoch THEN 'retired'
     WHEN t.expires_at<=now() THEN 'expired' ELSE 'prepared' END,NULL
 FROM scopes o JOIN release_guard.ticket t USING(scope)
 UNION ALL
 SELECT o.scope,'execution',e.committed_at,e.execution,
   CASE WHEN o.adapter<>'external_effect' THEN 'registered'
        WHEN EXISTS(SELECT FROM release_guard.writer_report w WHERE w.execution=e.execution)
        THEN 'writer_returned' ELSE 'unknown' END,
   CASE WHEN o.adapter='external_effect' THEN '已提交执行意图，实际效果须核原业务回执' END
 FROM scopes o JOIN release_guard.execution e USING(scope)
)
SELECT json_build_object('event_id',e.scope||':'||kind||':'||coalesce(execution::text,'start'),
 'authority',CASE WHEN o.src->>'authority' IN ('multica','guard_signed') THEN o.src->>'authority' ELSE 'UNKNOWN' END,'source_revision',coalesce(nullif(o.src->'source_revision','null'::jsonb),'"UNKNOWN"'::jsonb),
 'logical_id',coalesce(o.src->>'logical_id','UNKNOWN'),'source_id',coalesce(o.src->>'source_id','UNKNOWN'),
 'sync_at','UNKNOWN','scope',o.scope,'workspace_id',o.workspace,'project_id',o.project,'issue_id',o.issue_id,
 'at',at,'level','L'||o.level,'action',o.action,'purpose',o.purpose,'kind',kind,
 'execution_id',execution,'status',status,'reason',reason,'remaining',o.remaining)
FROM events e JOIN scopes o USING(scope)
ORDER BY at DESC,e.scope,kind,execution LIMIT 501;
COMMIT;
