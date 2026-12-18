-- Native owner/admin replies under explicit workspace policy. No public endpoint, no changes to existing scopes.
BEGIN;
SET LOCAL lock_timeout='1500ms';
CREATE INDEX IF NOT EXISTS guard_issue_scope ON release_guard.origin(issue_id);
CREATE TABLE IF NOT EXISTS guard_evidence.native_workspace (
 workspace_id uuid PRIMARY KEY, excluded uuid[] NOT NULL, fingerprint text NOT NULL);
REVOKE ALL ON guard_evidence.native_workspace FROM PUBLIC;
GRANT SELECT(id,role,created_at) ON public.member TO release_guard_owner;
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

CREATE OR REPLACE FUNCTION release_guard.conflicting_request(iid uuid,qid uuid,candidate text,purpose text,op text)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM public.comment c
  WHERE c.issue_id=iid AND c.id<>qid AND c.type='comment'
    AND starts_with(c.content,E'是否同意以下限定授权？\nAUTHZ-REQUEST/1 ')
    AND CASE WHEN substr(c.content,length(E'是否同意以下限定授权？\nAUTHZ-REQUEST/1 ')+1) IS JSON OBJECT WITH UNIQUE KEYS
       THEN substr(c.content,length(E'是否同意以下限定授权？\nAUTHZ-REQUEST/1 ')+1)::jsonb @>
           jsonb_build_object('action',op,'candidate',candidate,'purpose',purpose)
       ELSE true END)
$$;
REVOKE ALL ON FUNCTION release_guard.conflicting_request(uuid,uuid,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.conflicting_request(uuid,uuid,text,text,text) TO release_guard_owner;

-- Only contiguous, unchanged-identity revisions from the native edit journal qualify.
CREATE OR REPLACE FUNCTION release_guard.reply_version(cid uuid, rev bigint, body text, modified timestamptz, approving boolean)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT CASE WHEN rev=1 THEN true WHEN rev>1 THEN
  (SELECT count(*)=rev-1 AND bool_and(valid AND (NOT approving OR NOT stopped)
     AND (revision=2 OR (prev=before_sha AND prev_time<changed)))
     AND bool_or(revision=rev AND after_sha=encode(sha256(convert_to(body,'UTF8')),'hex')
                 AND changed<=modified)
   FROM (SELECT *,lag(after_sha) OVER w AS prev,lag(changed) OVER w AS prev_time
     FROM release_guard.reply_edit WHERE id=cid AND revision>=2 WINDOW w AS (ORDER BY revision)) history)
  ELSE false END
$$;
REVOKE ALL ON FUNCTION release_guard.reply_version(uuid,bigint,text,timestamptz,boolean) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.reply_version(uuid,bigint,text,timestamptz,boolean) TO release_guard_owner;

-- The server resolves the question and member reply. No caller-supplied author, role, level or quota.
CREATE OR REPLACE FUNCTION release_guard.bind_source(token_digest text, task uuid, candidate text, purpose text,op text)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog SET lock_timeout='1s' AS $$
DECLARE actor jsonb; ws uuid; pid uuid; iid uuid; holder uuid; reviewer uuid;
 q public.comment; a public.comment; data jsonb; doc jsonb; cfg jsonb; k text; shape jsonb;
 qid uuid; aid uuid; approval text; review_digest text; reason text; original text;
 hits int:=0; role_now text; membership uuid; mode text:='unchanged'; start_time timestamptz; end_time timestamptz;
BEGIN
 actor:=release_guard.context(token_digest,task);
 IF actor IS NULL THEN RETURN NULL; END IF;
 IF current_setting('transaction_isolation')<>'read committed' OR
    candidate !~ '^[0-9a-f]{64}$' OR purpose !~ '^[a-zA-Z0-9._-]{1,128}$'
 THEN RETURN jsonb_build_object('status','blocked','reason','invalid_request'); END IF;
 ws:=(actor->>'workspace')::uuid; pid:=(actor->>'project')::uuid;
 iid:=(actor->>'issue')::uuid; holder:=(actor->>'agent')::uuid;
 IF NOT EXISTS(SELECT FROM guard_evidence.native_workspace WHERE workspace_id=ws AND iid<>ALL(excluded)
                 AND fingerprint=release_guard.extra_identity(ws))
 THEN RETURN jsonb_build_object('status','blocked','reason','coverage_unavailable'); END IF;
 IF op IS NULL OR op NOT IN ('qualification.register','sample.adopt','recording.claim','recording.produce',
       'recording.batch','recording.rework','recording.reuse','cover.claim','cover.adopt','cover.produce',
       'episode.accept','media.publish','artifact.freeze')
 THEN RETURN jsonb_build_object('status','blocked','reason','unsupported_action'); END IF;
 shape:=jsonb_build_array(ws,pid,iid,op,candidate,purpose);
 PERFORM pg_advisory_xact_lock(hashtextextended(shape::text,78211));
 SELECT scope INTO k FROM release_guard.sources WHERE target=shape;
 IF k IS NOT NULL THEN
   SELECT config INTO STRICT cfg FROM release_guard.origin WHERE scope=k;
   IF cfg->>'auto_bound' IS DISTINCT FROM 'true' OR cfg->>'agent' IS DISTINCT FROM holder::text
   THEN RETURN jsonb_build_object('status','blocked','reason','binding_conflict'); END IF;
 END IF;
 -- Parse only native request markers, in the current issue. A second matching question is ambiguous.
 FOR q IN SELECT * FROM public.comment WHERE issue_id=iid AND workspace_id=ws AND type='comment'
               AND starts_with(content,E'是否同意以下限定授权？\nAUTHZ-REQUEST/1 ')
 LOOP
   original:=substr(q.content,length(E'是否同意以下限定授权？\nAUTHZ-REQUEST/1 ')+1);
   IF NOT (original IS JSON OBJECT WITH UNIQUE KEYS) THEN
      RETURN jsonb_build_object('status','blocked','reason','ambiguous_request'); END IF;
   data:=original::jsonb;
   IF data->>'candidate'=candidate AND data->>'purpose'=purpose AND data->>'action'=op THEN
      hits:=hits+1; qid:=q.id; doc:=data;
   END IF;
 END LOOP;
 IF hits<>1 THEN RETURN jsonb_build_object('status','blocked','reason',
    CASE WHEN hits=0 THEN 'question_missing' ELSE 'ambiguous_request' END); END IF;
 SELECT * INTO STRICT q FROM public.comment WHERE id=qid;
 IF NOT release_guard.reply_version(q.id,q.revision,q.content,q.updated_at,true) OR q.deleted_at IS NOT NULL OR doc->>'issue' IS DISTINCT FROM iid::text
   OR doc->>'project' IS DISTINCT FROM pid::text OR doc->>'workspace' IS DISTINCT FROM ws::text
   OR doc->>'agent' IS DISTINCT FROM holder::text OR NOT (doc ?& ARRAY['max_uses','valid_from','valid_until','reviewer'])
   OR (doc-ARRAY['workspace','project','issue','agent','reviewer','action','purpose','candidate','max_uses','valid_from','valid_until','executions','subjects','option_label'])<>'{}'
   OR jsonb_typeof(doc->'max_uses')<>'number' OR doc->>'max_uses' !~ '^[1-9][0-9]{0,8}$'
   OR jsonb_typeof(doc->'candidate')<>'string' OR jsonb_typeof(doc->'purpose')<>'string'
   OR (q.author_type='member' AND NOT EXISTS(SELECT FROM public.member WHERE workspace_id=ws AND user_id=q.author_id))
   OR (q.author_type='agent' AND q.author_id<>holder)
   OR (q.author_type='agent' AND NOT EXISTS(SELECT FROM public.agent_task_queue t WHERE t.id=q.source_task_id
        AND t.agent_id=q.author_id AND t.issue_id=iid AND t.status IN ('running','completed')))
   OR q.author_type NOT IN ('agent','member')
 THEN RETURN jsonb_build_object('status','blocked','reason','scope_or_revision'); END IF;
 IF (doc ? 'option_label' AND (op NOT IN ('sample.adopt','cover.adopt') OR doc->>'option_label' IS DISTINCT FROM 'B'))
   OR (op='qualification.register' AND doc ?| ARRAY['executions','subjects'])
 THEN RETURN jsonb_build_object('status','blocked','reason','unexpected_effect'); END IF;
 IF op<>'qualification.register' THEN
   IF jsonb_typeof(doc->'executions') IS DISTINCT FROM 'array' OR jsonb_typeof(doc->'subjects') IS DISTINCT FROM 'array'
   THEN RETURN jsonb_build_object('status','blocked','reason','operations_missing'); END IF;
   IF jsonb_array_length(doc->'executions') NOT BETWEEN (doc->>'max_uses')::int AND 64
      OR jsonb_array_length(doc->'subjects')<>jsonb_array_length(doc->'executions')
      OR (doc ? 'option_label' AND jsonb_array_length(doc->'executions')<>1)
      OR (SELECT jsonb_agg(DISTINCT value ORDER BY value) FROM jsonb_array_elements_text(doc->'executions')) IS DISTINCT FROM doc->'executions'
      OR EXISTS(SELECT FROM jsonb_array_elements_text(doc->'executions') WHERE value<>value::uuid::text)
      OR encode(sha256(convert_to(replace((doc->'executions')::text,', ',','),'UTF8')),'hex')<>candidate
   THEN RETURN jsonb_build_object('status','blocked','reason','operations_mismatch'); END IF;
 END IF;
 reviewer:=(doc->>'reviewer')::uuid;
 start_time:=(doc->>'valid_from')::timestamptz;
 end_time:=(doc->>'valid_until')::timestamptz;
 IF start_time IS NULL OR start_time>clock_timestamp() OR doc->>'valid_from' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$'
   OR (end_time IS NULL AND doc->'valid_until' IS DISTINCT FROM 'null'::jsonb)
   OR (end_time IS NOT NULL AND (doc->>'valid_until' !~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$' OR end_time<=clock_timestamp()))
 THEN RETURN jsonb_build_object('status','blocked','reason','outside_period'); END IF;
 IF reviewer=holder OR NOT EXISTS(SELECT FROM public.agent WHERE id=reviewer AND workspace_id=ws AND archived_at IS NULL)
 THEN RETURN jsonb_build_object('status','blocked','reason','independent_reviewer_missing'); END IF;
 SELECT count(*),(array_agg(id))[1] INTO hits,aid FROM public.comment
 WHERE parent_id=qid AND issue_id=iid AND workspace_id=ws AND author_type='member' AND type='comment'
   AND release_guard.native_answer(content,op,doc->>'option_label')<>'neutral';
 IF hits<>1 THEN RETURN jsonb_build_object('status','blocked','reason',
   CASE WHEN hits=0 THEN 'answer_missing' ELSE 'ambiguous_answer' END); END IF;
 SELECT * INTO STRICT a FROM public.comment WHERE id=aid;
 SELECT role,id INTO role_now,membership FROM public.member WHERE workspace_id=ws AND user_id=a.author_id
    AND created_at<=a.created_at FOR SHARE;
 IF role_now IS NULL OR role_now NOT IN ('owner','admin')
 THEN RETURN jsonb_build_object('status','blocked','reason','native_role_denied'); END IF;
 IF a.deleted_at IS NOT NULL OR NOT release_guard.reply_version(a.id,a.revision,a.content,a.updated_at,true) OR (q.revision>1 AND q.updated_at>=a.created_at) OR q.created_at>=a.created_at OR a.created_at>clock_timestamp()
   OR EXISTS(SELECT FROM public.comment WHERE parent_id=aid AND author_type='member' AND release_guard.native_answer(content,op,NULL)<>'neutral')
 THEN RETURN jsonb_build_object('status','blocked','reason','answer_unconfirmed'); END IF;
 reason:=release_guard.native_answer(a.content,op,doc->>'option_label');
 IF reason<>'yes' THEN
   RETURN jsonb_build_object('status','blocked','reason','answer_unconfirmed','intent',reason,
           'answer_id',a.id,'question_id',q.id,'execution_authorized',false);
 END IF;
 approval:=encode(sha256(convert_to(a.content,'UTF8')),'hex');
 IF k IS NOT NULL AND (cfg->>'authorization_source'<>aid::text OR cfg->>'question'<>qid::text)
 THEN RETURN jsonb_build_object('status','blocked','reason','binding_conflict'); END IF;
 IF k IS NULL THEN
   -- Lock only at the first baseline. Never wait behind a native writer.
   LOCK TABLE public.comment IN SHARE ROW EXCLUSIVE MODE NOWAIT;
   IF NOT EXISTS(SELECT FROM public.comment n WHERE n.id=qid AND to_jsonb(n)=to_jsonb(q))
      OR NOT EXISTS(SELECT FROM public.comment n WHERE n.id=aid AND to_jsonb(n)=to_jsonb(a))
      OR (SELECT count(*) FROM public.comment WHERE parent_id IN(qid,aid) AND author_type='member' AND release_guard.native_answer(content,op,NULL)<>'neutral')<>1
      OR release_guard.conflicting_request(iid,qid,candidate,purpose,op)
      OR release_guard.context(token_digest,task) IS DISTINCT FROM actor
   THEN RETURN jsonb_build_object('status','blocked','reason','version_changed'); END IF;
   k:='native_'||replace(aid::text,'-','');
   review_digest:=encode(sha256(convert_to(jsonb_build_array(qid,q.revision,q.content,aid,a.revision,a.content,a.author_id)::text,'UTF8')),'hex');
   SELECT jsonb_object_agg(id::text,jsonb_build_array(author_type,author_id,encode(sha256(convert_to(content,'UTF8')),'hex')))
     INTO cfg FROM public.comment WHERE id IN(qid,aid);
   cfg:=doc||jsonb_build_object('id',k,'decision_id',k,'adapter',CASE WHEN op='qualification.register' THEN 'signed_qualification' ELSE 'external_effect' END,
     'auto_bound',true,'question',qid,'question_revision',q.revision,'answer_revision',a.revision,'approved_at',CASE WHEN a.revision>1 THEN a.updated_at ELSE a.created_at END,'membership',membership,'approver',a.author_id,'authorization_source',aid,
     'channel',coalesce(nullif(to_jsonb(a)->>'actor_source',''),'UNKNOWN'),'review_digest',review_digest,
     'level',CASE WHEN op='media.publish' THEN 3 ELSE 2 END,'independent',true,'policy',encode(sha256(convert_to(op||'/native/v1','UTF8')),'hex'),
     'require_lead',false,'ttl',120,'references',jsonb_build_array('review'),
     'authorizers',jsonb_build_array(holder,a.author_id,reviewer),
     'asset',NULL,'asset_sha256',NULL,'baseline_policy','current_then_journal','anchors',cfg,
     'revokers',jsonb_build_array('member:'||a.author_id,'agent:'||reviewer,'agent:'||holder),
     'stop',jsonb_build_array('AUTHZ-STOP/1','AUTHZ-PAUSE/1'),'targeted',jsonb_build_array('AUTHZ-REVOKE/1'),
     'withdrawal','(^|[。！;；，,[:space:]])(本人|我|请|现在|立即|该授权|本次授权|此授权|[[:space:]])*(撤回|撤销|作废|暂停|暂缓|取消|收回|停止|终止|不同意|不要执行|先不要执行|先别执行)');
   INSERT INTO release_guard.journal(scope,comment_id,event,after_image)
     SELECT k,id,'baseline',release_guard.image(n,cfg) FROM public.comment n WHERE issue_id=iid ORDER BY id;
   INSERT INTO release_guard.origin(scope,config,issue_id,started,baseline_sha256,trigger_identity,roots,rows)
     SELECT k,cfg,iid,clock_timestamp(),encode(sha256(convert_to(jsonb_agg(after_image ORDER BY comment_id)::text,'UTF8')),'hex'),
       release_guard.trigger_identity(),count(*) FILTER(WHERE after_image->>'parent' IS NULL),count(*)
       FROM release_guard.journal WHERE scope=k;
   INSERT INTO release_guard.sources VALUES(k,k,aid,'multica',a.revision,approval,shape);
   mode:='bound';
 END IF;
 IF NOT EXISTS(SELECT FROM release_guard.origin WHERE scope=k AND intact AND NOT suspended
     AND trigger_identity=release_guard.trigger_identity() AND boot=pg_postmaster_start_time())
   OR EXISTS(SELECT FROM release_guard.fault WHERE issue_id=iid)
   OR coalesce((cfg->>'question_revision')::bigint,1)<>q.revision OR release_guard.proof(k)->>'valid' IS DISTINCT FROM 'true'
   OR EXISTS(SELECT FROM release_guard.journal j WHERE j.scope=k AND j.after_image->>'signals' IS NOT NULL AND release_guard.signal_pending(j))
 THEN RETURN jsonb_build_object('status','blocked','reason','revoked_or_disputed'); END IF;
 RETURN jsonb_build_object('status',mode,'scope',k,'source_id',aid,'review_digest',cfg->>'review_digest',
        'channel',cfg->>'channel','execution_authorized',false);
EXCEPTION WHEN lock_not_available THEN RETURN jsonb_build_object('status','blocked','reason','busy');
 WHEN invalid_text_representation OR invalid_datetime_format OR datetime_field_overflow OR numeric_value_out_of_range
 THEN RETURN jsonb_build_object('status','blocked','reason','invalid_request');
 WHEN unique_violation THEN RETURN jsonb_build_object('status','blocked','reason','binding_conflict');
END $$;
REVOKE ALL ON FUNCTION release_guard.bind_source(text,uuid,text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.bind_source(text,uuid,text,text,text) TO release_guard_reader;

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
 SELECT coalesce(jsonb_agg(
   CASE WHEN o.config->>'adapter'='external_effect' THEN o.config||jsonb_build_object('review_ref',(
      SELECT CASE WHEN count(*)=1 THEN (jsonb_agg(jsonb_build_object('id',c.id,'revision',1,
           'sha',encode(sha256(convert_to(c.content,'UTF8')),'hex'))))->0 END
      FROM public.comment c WHERE c.issue_id=o.issue_id AND c.workspace_id=(a->>'workspace')::uuid
       AND c.author_type='agent' AND c.author_id=(o.config->>'reviewer')::uuid
       AND c.type='comment' AND c.deleted_at IS NULL AND c.revision=1
       AND c.content=('/note'||chr(10)||chr(10)||'QUALIFICATION-REVIEW/1 '||(o.config->>'review_digest'))
   )) ELSE o.config END ORDER BY o.scope),'[]'::jsonb) FROM active,release_guard.origin o
 WHERE o.issue_id=(a->>'issue')::uuid AND o.config->>'project'=a->>'project'
   AND o.config->>'workspace'=a->>'workspace' AND o.config->>'agent'=a->>'agent'
   AND o.config->>'auto_bound'='true' AND (wanted='*' OR o.scope=wanted)
$$;
REVOKE ALL ON FUNCTION release_guard.native_rules(text,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.native_rules(text,uuid,text) TO release_guard_reader;
-- Delegation is read-only. All issuance and consumption still use context() and snapshot().
CREATE OR REPLACE FUNCTION release_guard.route_actor(token_digest text, task uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT jsonb_build_object('workspace',i.workspace_id,'project',i.project_id,'agent',q.agent_id,
       'issue',i.id,'task',q.id,'lead',p.lead_id,'specialist',i.assignee_id)
 FROM public.task_token t JOIN public.agent_task_queue q ON q.id=t.task_id AND q.agent_id=t.agent_id
 JOIN public.issue i ON i.id=q.issue_id AND i.workspace_id=t.workspace_id
 JOIN public.project p ON p.id=i.project_id AND p.workspace_id=i.workspace_id
 JOIN public.agent a ON a.id=q.agent_id AND a.workspace_id=i.workspace_id AND a.archived_at IS NULL
 JOIN public.member m ON m.workspace_id=i.workspace_id AND m.user_id=t.user_id
 WHERE t.token_hash=token_digest AND q.id=task AND t.expires_at>clock_timestamp()
   AND q.status='running' AND q.started_at<=clock_timestamp() AND q.completed_at IS NULL
   AND i.status='in_progress' AND i.assignee_type='agent' AND p.lead_type='agent'
   AND q.agent_id IN (i.assignee_id,p.lead_id)
   AND p.archived_at IS NULL AND p.visibility='workspace' AND NOT pg_is_in_recovery()
$$;
REVOKE ALL ON FUNCTION release_guard.route_actor(text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.route_actor(text,uuid) TO release_guard_reader;

-- A native task may consult just one parent/reply pair on its own active issue.
-- Never reachable through the board or the cloud read connection. No writes or permission result.
CREATE OR REPLACE FUNCTION release_guard.reply_intent(token_digest text,task uuid,answer_id uuid,kind text)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 WITH active AS MATERIALIZED (SELECT coalesce(release_guard.route_actor(token_digest,task),release_guard.context(token_digest,task)) AS ctx)
 SELECT jsonb_build_object('question_id',q.id,'question_parent_id',q.parent_id,'answer_id',a.id,'question_revision',q.revision,
   'answer_revision',a.revision,'workspace',q.workspace_id,'issue',q.issue_id,'project',ctx->>'project',
   'kind',kind,'question_author',q.author_id,'question',q.content,'answer',a.content) || release_guard.reply_meaning(q.content,a.content,kind)
 FROM active JOIN public.comment a ON a.issue_id=(ctx->>'issue')::uuid AND a.workspace_id=(ctx->>'workspace')::uuid
 JOIN public.comment q ON q.id=a.parent_id AND q.issue_id=a.issue_id AND q.workspace_id=a.workspace_id
 JOIN public.member m ON m.workspace_id=a.workspace_id AND m.user_id=a.author_id
 WHERE a.id=answer_id AND a.author_type='member' AND a.type='comment' AND q.type='comment'
   AND a.deleted_at IS NULL AND q.deleted_at IS NULL AND a.created_at>q.created_at
   AND release_guard.reply_version(a.id,a.revision,a.content,a.updated_at,false) AND release_guard.reply_version(q.id,q.revision,q.content,q.updated_at,false)
   AND (q.revision=1 OR q.updated_at<a.created_at)
   AND NOT EXISTS(SELECT FROM release_guard.fault WHERE issue_id=q.issue_id)
   AND m.created_at<=a.created_at AND m.role IN ('owner','admin')
   AND q.author_type='agent' AND (q.author_id=(ctx->>'agent')::uuid OR (kind IN ('choice','feedback','continuation') AND q.author_id=(ctx->>'lead')::uuid))
   AND EXISTS(SELECT FROM public.agent_task_queue t WHERE t.id=q.source_task_id
       AND t.agent_id=q.author_id AND t.issue_id=q.issue_id AND t.status IN ('running','completed'))
   AND octet_length(a.content)+octet_length(q.content)<=6000
   AND NOT EXISTS(SELECT FROM public.comment c WHERE c.parent_id IN (a.id,q.id)
      AND c.author_type='member' AND c.id<>a.id AND release_guard.native_answer(c.content,kind,NULL)<>'neutral')
$$;
REVOKE ALL ON FUNCTION release_guard.reply_intent(text,uuid,uuid,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.reply_intent(text,uuid,uuid,text) TO release_guard_reader;

CREATE OR REPLACE FUNCTION release_guard.native_authority(cfg jsonb)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM guard_evidence.native_workspace w JOIN public.member m ON m.workspace_id=w.workspace_id
    JOIN public.agent r ON r.workspace_id=w.workspace_id
    WHERE w.workspace_id=(cfg->>'workspace')::uuid AND w.fingerprint=release_guard.extra_identity(w.workspace_id)
      AND r.id=(cfg->>'reviewer')::uuid AND r.archived_at IS NULL
      AND m.user_id=(cfg->>'approver')::uuid AND m.id=(cfg->>'membership')::uuid AND m.role IN ('owner','admin'))
    AND NOT release_guard.conflicting_request((cfg->>'issue')::uuid,(cfg->>'question')::uuid,cfg->>'candidate',cfg->>'purpose',cfg->>'action')
    AND NOT EXISTS(SELECT FROM release_guard.journal j WHERE j.scope=cfg->>'id'
        AND j.after_image->>'parent' IN (cfg->>'question',cfg->>'authorization_source') AND j.after_image->>'kind'='member'
        AND j.comment_id<>(cfg->>'authorization_source')::uuid
        AND NOT EXISTS(SELECT FROM public.comment c WHERE c.id=j.comment_id AND c.revision=1
           AND encode(sha256(convert_to(c.content,'UTF8')),'hex')=j.after_image->>'sha'
           AND release_guard.native_answer(c.content,'stop',NULL)='neutral'))
    AND NOT EXISTS(SELECT FROM jsonb_each(cfg->'anchors') a WHERE NOT EXISTS(
      SELECT FROM public.comment c WHERE c.id=a.key::uuid AND c.issue_id=(cfg->>'issue')::uuid
        AND c.workspace_id=(cfg->>'workspace')::uuid AND c.deleted_at IS NULL
        AND c.revision=coalesce((cfg->>(CASE WHEN a.key=cfg->>'question' THEN 'question_revision' ELSE 'answer_revision' END))::bigint,1)
        AND a.value=jsonb_build_array(c.author_type,c.author_id,encode(sha256(convert_to(c.content,'UTF8')),'hex'))))
$$;
REVOKE ALL ON FUNCTION release_guard.native_authority(jsonb) FROM PUBLIC;
-- Bounded, credential-free view for the current lead and the actual assignee.
CREATE OR REPLACE FUNCTION release_guard.route_check(token_digest text,task uuid,binding text,op_id uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 WITH caller AS MATERIALIZED (SELECT release_guard.route_actor(token_digest,task) AS a)
 SELECT jsonb_build_object('actor',a,'scope',o.scope,'execution',op_id,'action',c->'action',
     'candidate',c->'candidate','purpose',c->'purpose','review',review.id,'review_sha',review.sha,
     'status',CASE WHEN e.execution IS NOT NULL THEN
        CASE WHEN w.execution IS NOT NULL THEN 'writer_returned' ELSE 'committed' END
        WHEN t.execution IS NOT NULL AND (t.used_at IS NOT NULL OR t.expires_at>clock_timestamp()) THEN 'pending'
        WHEN o.intact AND NOT o.suspended AND o.boot=pg_postmaster_start_time()
         AND o.trigger_identity=release_guard.trigger_identity()
         AND release_guard.native_authority(c) AND release_guard.proof(o.scope)->>'valid'='true'
         AND (c->>'valid_from')::timestamptz<=clock_timestamp()
         AND ((c->>'valid_until') IS NULL OR (c->>'valid_until')::timestamptz>clock_timestamp())
         AND NOT EXISTS(SELECT FROM release_guard.journal j WHERE j.scope=binding AND j.after_image->>'signals' IS NOT NULL AND release_guard.signal_pending(j))
         AND NOT EXISTS(SELECT FROM release_guard.fault WHERE issue_id=o.issue_id)
         AND (SELECT count(*) FROM release_guard.ticket WHERE scope=o.scope AND used_at IS NOT NULL)<(c->>'max_uses')::int
         AND review.id IS NOT NULL THEN 'eligible' ELSE 'blocked' END)
 FROM caller JOIN release_guard.origin o ON o.issue_id=(a->>'issue')::uuid
 CROSS JOIN LATERAL (SELECT o.config AS c) cfg
 LEFT JOIN release_guard.ticket t ON t.execution=op_id AND t.scope=o.scope
 LEFT JOIN release_guard.execution e ON e.execution=t.execution AND e.scope=o.scope
 LEFT JOIN release_guard.writer_report w ON w.execution=e.execution
 LEFT JOIN LATERAL (
    SELECT (array_agg(r.id))[1] id, min(encode(sha256(convert_to(r.content,'UTF8')),'hex')) sha
    FROM public.comment r JOIN public.agent_task_queue qr ON qr.id=r.source_task_id
    WHERE r.issue_id=o.issue_id AND r.workspace_id=(a->>'workspace')::uuid AND r.author_type='agent'
      AND r.author_id=(c->>'reviewer')::uuid AND r.author_id<>(c->>'agent')::uuid
      AND r.revision=1 AND r.deleted_at IS NULL AND r.type='comment' AND qr.agent_id=r.author_id
      AND qr.issue_id=o.issue_id AND qr.status='completed' AND qr.started_at<=r.created_at
      AND qr.completed_at>=r.updated_at AND r.created_at>=(c->>'approved_at')::timestamptz
      AND r.content=('/note'||chr(10)||chr(10)||'QUALIFICATION-REVIEW/1 '||(c->>'review_digest'))
    HAVING count(*)=1
 ) review ON true
 WHERE o.scope=binding AND c->>'auto_bound'='true' AND c->>'agent'=a->>'specialist'
   AND c->>'workspace'=a->>'workspace' AND c->>'project'=a->>'project'
   AND c->>'action' IN ('cover.claim','recording.claim','recording.produce','recording.rework','cover.adopt')
   AND c->'executions' ? op_id::text AND EXISTS(SELECT FROM public.agent g WHERE g.id=(c->>'agent')::uuid
      AND g.workspace_id=(a->>'workspace')::uuid AND g.archived_at IS NULL)
$$;
REVOKE ALL ON FUNCTION release_guard.route_check(text,uuid,text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.route_check(text,uuid,text,uuid) TO release_guard_reader;
RESET ROLE;
COMMIT;
