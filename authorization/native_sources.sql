-- Private verified issuer path. No public endpoint, no changes to existing scopes.
BEGIN;
SET LOCAL lock_timeout='1500ms';
CREATE INDEX IF NOT EXISTS guard_issue_scope ON release_guard.origin(issue_id);
CREATE TABLE IF NOT EXISTS guard_evidence.native_workspace (
 workspace_id uuid PRIMARY KEY, excluded uuid[] NOT NULL, fingerprint text NOT NULL);
REVOKE ALL ON guard_evidence.native_workspace FROM PUBLIC;
GRANT SELECT(role) ON public.member TO release_guard_owner;
GRANT SELECT ON guard_evidence.native_workspace TO release_guard_owner;

CREATE OR REPLACE FUNCTION release_guard.extra_identity(ws uuid) RETURNS text
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT CASE WHEN count(*)=3 AND bool_and(tgenabled='A' AND tgfoid='release_guard.capture()'::regprocedure)
 THEN string_agg(format('%s:%s:%s',tgname,oid,xmin),',' ORDER BY tgname) END
 FROM pg_trigger WHERE tgrelid='public.comment'::regclass AND tgname IN
 ('guard_'||replace(ws::text,'-','')||'_add','guard_'||replace(ws::text,'-','')||'_edit',
  'guard_'||replace(ws::text,'-','')||'_drop')
$$;
REVOKE ALL ON FUNCTION release_guard.extra_identity(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.extra_identity(uuid) TO release_guard_owner;

-- Once per explicitly enabled workspace. No trigger per question or grant.
CREATE OR REPLACE FUNCTION guard_evidence.enable_native(ws uuid) RETURNS void
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE prefix text:='guard_'||replace(ws::text,'-',''); skip_ids uuid[]; old_filter text; new_filter text;
BEGIN
 IF EXISTS(SELECT FROM guard_evidence.native_workspace WHERE workspace_id=ws) THEN
   IF NOT EXISTS(SELECT FROM guard_evidence.native_workspace WHERE workspace_id=ws
                 AND fingerprint=release_guard.extra_identity(ws)) THEN RAISE EXCEPTION 'capture_changed'; END IF;
   RETURN;
 END IF;
 LOCK TABLE public.comment IN SHARE ROW EXCLUSIVE MODE;
 SELECT coalesce(array_agg(DISTINCT issue_id),'{}') INTO skip_ids FROM release_guard.origin;
 old_filter:=format('OLD.workspace_id=%L::uuid AND OLD.issue_id<>ALL(%L::uuid[])',ws,skip_ids);
 new_filter:=replace(old_filter,'OLD.','NEW.');
 EXECUTE format('CREATE TRIGGER %I AFTER INSERT ON public.comment FOR EACH ROW WHEN (%s) EXECUTE FUNCTION release_guard.capture()',prefix||'_add',new_filter);
 EXECUTE format('CREATE TRIGGER %I AFTER DELETE ON public.comment FOR EACH ROW WHEN (%s) EXECUTE FUNCTION release_guard.capture()',prefix||'_drop',old_filter);
 EXECUTE format('CREATE TRIGGER %I AFTER UPDATE ON public.comment FOR EACH ROW WHEN ((%s) OR (%s)) EXECUTE FUNCTION release_guard.capture()',prefix||'_edit',old_filter,new_filter);
 EXECUTE format('ALTER TABLE public.comment ENABLE ALWAYS TRIGGER %I',prefix||'_add');
 EXECUTE format('ALTER TABLE public.comment ENABLE ALWAYS TRIGGER %I',prefix||'_edit');
 EXECUTE format('ALTER TABLE public.comment ENABLE ALWAYS TRIGGER %I',prefix||'_drop');
 INSERT INTO guard_evidence.native_workspace VALUES(ws,skip_ids,release_guard.extra_identity(ws));
END $$;
REVOKE ALL ON FUNCTION guard_evidence.enable_native(uuid) FROM PUBLIC;

-- Invoker privileges only. accept_verified remains a private sink, never an Agent credential.
CREATE OR REPLACE FUNCTION guard_evidence.enroll_verified(doc jsonb,digest text,reviewer uuid) RETURNS text
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE p jsonb:=doc->'payload'; c jsonb:=doc->'confirmation'; k text:=doc->>'logical_id';
 ws uuid:=(p->>'workspace')::uuid; pid uuid:=(p->>'project')::uuid; iid uuid:=(p->>'issue')::uuid;
 actor uuid:=(p->>'agent')::uuid; owner_id uuid:=(p->>'approver')::uuid;
 qid uuid:=(c->>'question_id')::uuid; aid uuid:=(c->>'reply_id')::uuid;
 response text; cfg jsonb; former jsonb; shape jsonb; enrolled text; revision bigint:=(doc->>'revision')::bigint;
BEGIN
 IF (p->>'action'='qualification.register' AND p->>'level'='2' AND p->'independent'='true'
     AND c->>'channel'='multica' AND c->>'respondent'=owner_id::text AND c->>'meaning'='explicit_grant'
     AND k='native_'||replace(aid::text,'-','') AND doc->>'source_id'=aid::text
     AND actor<>reviewer AND actor<>owner_id AND reviewer<>owner_id AND qid<>aid
     AND c->>'question_revision'='1' AND c->>'reply_revision'='1') IS NOT TRUE
 THEN RAISE EXCEPTION 'untrusted_scope'; END IF;
 PERFORM pg_advisory_xact_lock(hashtextextended(k,78211));
 SELECT config INTO former FROM release_guard.origin WHERE scope=k FOR UPDATE;
 IF former IS NOT NULL AND (former->>'auto_bound' IS DISTINCT FROM 'true'
         OR former->>'reviewer' IS DISTINCT FROM reviewer::text) THEN RAISE EXCEPTION 'binding_conflict'; END IF;
 shape:=jsonb_build_array(ws,pid,iid,p->'action',p->'candidate',p->'purpose');
 IF former IS NULL THEN
   IF revision<>1 OR doc->>'state'<>'active' THEN RAISE EXCEPTION 'initial_state'; END IF;
   IF NOT EXISTS(SELECT FROM guard_evidence.native_workspace WHERE workspace_id=ws AND iid<>ALL(excluded)
                    AND fingerprint=release_guard.extra_identity(ws)) THEN RAISE EXCEPTION 'coverage_unavailable'; END IF;
   -- Serialize first baseline only. A busy writer wins; import is safe to retry by original ID.
   LOCK TABLE public.comment IN SHARE ROW EXCLUSIVE MODE NOWAIT;
   IF EXISTS(SELECT FROM release_guard.sources WHERE target=shape OR source_id=aid)
      OR EXISTS(SELECT FROM guard_evidence.original WHERE original.revision=1 AND envelope#>>'{confirmation,channel}'='multica'
        AND envelope#>>'{confirmation,question_id}'=qid::text)
   THEN RAISE EXCEPTION 'duplicate_source'; END IF;
 END IF;
 IF doc->>'state'='active' THEN
   IF NOT EXISTS(SELECT FROM public.issue i JOIN public.project pr ON pr.id=i.project_id AND pr.workspace_id=i.workspace_id
    JOIN public.member m ON m.workspace_id=i.workspace_id AND m.user_id=owner_id AND m.role IN ('owner','admin')
    JOIN public.agent a ON a.id=actor AND a.workspace_id=ws AND a.archived_at IS NULL
    JOIN public.agent r ON r.id=reviewer AND r.workspace_id=ws AND r.archived_at IS NULL
    WHERE i.id=iid AND i.workspace_id=ws AND i.project_id=pid AND i.assignee_type='agent' AND i.assignee_id=actor
    AND i.status='in_progress' AND pr.visibility='workspace' AND pr.archived_at IS NULL)
    THEN RAISE EXCEPTION 'native_membership_or_assignment'; END IF;
   IF NOT EXISTS(SELECT FROM public.comment q JOIN public.comment a ON a.parent_id=q.id
     WHERE q.id=qid AND a.id=aid AND q.issue_id=iid AND a.issue_id=iid AND q.workspace_id=ws AND a.workspace_id=ws
      AND q.type='comment' AND a.type='comment' AND q.deleted_at IS NULL AND a.deleted_at IS NULL
      AND q.revision=1 AND a.revision=1 AND q.created_at<a.created_at AND a.created_at<=clock_timestamp()
      AND a.author_type='member' AND a.author_id=owner_id AND a.source_task_id IS NULL
      AND a.content IN ('可以','同意','批准')
      AND encode(sha256(convert_to(q.content,'UTF8')),'hex')=c->>'question_sha256'
      AND encode(sha256(convert_to(a.content,'UTF8')),'hex')=c->>'reply_sha256')
    OR EXISTS(SELECT FROM public.comment WHERE parent_id=qid AND id<>aid AND author_type='member')
    OR EXISTS(SELECT FROM release_guard.fault WHERE issue_id=iid)
    OR (p->>'valid_until')::timestamptz<=clock_timestamp()
   THEN RAISE EXCEPTION 'missing_ambiguous_or_expired_answer'; END IF;
 END IF;
 response:=guard_evidence.accept_verified(doc,digest);
 IF response='unchanged' AND former IS NOT NULL THEN RETURN response; END IF;
 IF former IS NULL THEN
   SELECT jsonb_object_agg(id::text,jsonb_build_array(author_type,author_id,encode(sha256(convert_to(content,'UTF8')),'hex')))
     INTO cfg FROM public.comment WHERE id IN(qid,aid);
   cfg:=p||jsonb_build_object('id',k,'decision_id',k,'adapter','signed_qualification',
     'auto_bound',true,'question',qid,'reviewer',reviewer,'require_lead',false,'ttl',120,
     'references',jsonb_build_array('review'),'authorizers',jsonb_build_array(actor,owner_id,reviewer),
     'asset',NULL,'asset_sha256',NULL,'baseline_policy','current_then_journal','anchors',cfg,
     'revokers',jsonb_build_array('member:'||owner_id,'agent:'||reviewer,'agent:'||actor),
     'stop',jsonb_build_array('AUTHZ-STOP/1','AUTHZ-PAUSE/1'),'targeted',jsonb_build_array('AUTHZ-REVOKE/1'),
     'withdrawal','(^|[。！;；，,[:space:]])(本人|我|请|现在|立即|该授权|本次授权|此授权|[[:space:]])*(撤回|撤销|作废|暂停|取消|收回|停止|终止|不同意)');
   INSERT INTO release_guard.journal(scope,comment_id,event,after_image)
     SELECT k,id,'baseline',release_guard.image(n,cfg) FROM public.comment n WHERE issue_id=iid ORDER BY id;
   INSERT INTO release_guard.origin(scope,config,issue_id,started,baseline_sha256,trigger_identity,roots,rows)
     SELECT k,cfg,iid,clock_timestamp(),encode(sha256(convert_to(jsonb_agg(after_image ORDER BY comment_id)::text,'UTF8')),'hex'),
       release_guard.trigger_identity(),count(*) FILTER(WHERE after_image->>'parent' IS NULL),count(*)
       FROM release_guard.journal WHERE scope=k;
   INSERT INTO release_guard.sources VALUES(k,k,aid,'guard_signed',revision,digest,shape);
 ELSE
   cfg:=former;
   UPDATE release_guard.sources SET revision=(doc->>'revision')::bigint,evidence=digest
    WHERE scope=k AND source_id=aid AND authority='guard_signed' AND target=shape;
   IF NOT FOUND THEN RAISE EXCEPTION 'binding_conflict'; END IF;
 END IF;
 UPDATE release_guard.origin SET config=cfg||jsonb_build_object('formal',jsonb_build_object(
   'id',aid,'revision',revision,'sha',digest)),epoch=gen_random_uuid(),challenge=gen_random_uuid() WHERE scope=k;
 RETURN response;
END $$;
REVOKE ALL ON FUNCTION guard_evidence.enroll_verified(jsonb,text,uuid) FROM PUBLIC;

-- Only the private ticket stamp uses the row generations, never a public response.
CREATE OR REPLACE FUNCTION release_guard.native_generation(cfg jsonb)
RETURNS text LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT md5(concat_ws('/',m.id,m.xmin::text,r.xmin::text,a.xmin::text,i.xmin::text,p.xmin::text))
 FROM public.member m JOIN public.agent r ON r.workspace_id=m.workspace_id
 JOIN public.agent a ON a.workspace_id=m.workspace_id
 JOIN public.issue i ON i.workspace_id=m.workspace_id
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id
 WHERE m.user_id=(cfg->>'approver')::uuid AND m.workspace_id=(cfg->>'workspace')::uuid
    AND r.id=(cfg->>'reviewer')::uuid AND a.id=(cfg->>'agent')::uuid
    AND i.id=(cfg->>'issue')::uuid AND p.id=(cfg->>'project')::uuid
$$;
REVOKE ALL ON FUNCTION release_guard.native_generation(jsonb) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.native_generation(jsonb) TO release_guard_owner;
SET LOCAL ROLE release_guard_owner;
CREATE OR REPLACE FUNCTION release_guard.native_rules(token_digest text, task uuid, wanted text)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 WITH active AS MATERIALIZED (SELECT release_guard.context(token_digest,task) AS a)
 SELECT coalesce(jsonb_agg(o.config ORDER BY o.scope),'[]'::jsonb) FROM active,release_guard.origin o
 WHERE o.issue_id=(a->>'issue')::uuid AND o.config->>'project'=a->>'project'
   AND o.config->>'workspace'=a->>'workspace' AND o.config->>'agent'=a->>'agent'
   AND o.config->>'auto_bound'='true' AND (wanted='*' OR o.scope=wanted)
$$;
REVOKE ALL ON FUNCTION release_guard.native_rules(text,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.native_rules(text,uuid,text) TO release_guard_reader;
CREATE OR REPLACE FUNCTION release_guard.native_authority(cfg jsonb)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM guard_evidence.native_workspace w JOIN public.member m ON m.workspace_id=w.workspace_id
    JOIN public.agent r ON r.workspace_id=w.workspace_id
    WHERE w.workspace_id=(cfg->>'workspace')::uuid AND w.fingerprint=release_guard.extra_identity(w.workspace_id)
      AND r.id=(cfg->>'reviewer')::uuid AND r.archived_at IS NULL
      AND m.user_id=(cfg->>'approver')::uuid AND m.role IN ('owner','admin'))
    AND NOT EXISTS(SELECT FROM release_guard.journal j WHERE j.scope=cfg->>'id'
        AND j.after_image->>'parent' IN (cfg->>'question',cfg#>>'{formal,id}') AND j.after_image->>'kind'='member'
        AND j.comment_id<>(cfg#>>'{formal,id}')::uuid)
    AND NOT EXISTS(SELECT FROM jsonb_each(cfg->'anchors') a WHERE NOT EXISTS(
      SELECT FROM public.comment c WHERE c.id=a.key::uuid AND c.issue_id=(cfg->>'issue')::uuid
        AND c.workspace_id=(cfg->>'workspace')::uuid AND c.deleted_at IS NULL AND c.revision=1
        AND a.value=jsonb_build_array(c.author_type,c.author_id,encode(sha256(convert_to(c.content,'UTF8')),'hex'))))
$$;
REVOKE ALL ON FUNCTION release_guard.native_authority(jsonb) FROM PUBLIC;
COMMIT;
