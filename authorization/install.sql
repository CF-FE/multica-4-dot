\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='1500ms';
SET LOCAL statement_timeout='12s';
CREATE ROLE release_guard_owner NOLOGIN NOINHERIT;
CREATE ROLE release_guard_reader LOGIN NOINHERIT CONNECTION LIMIT 3 PASSWORD NULL;
ALTER ROLE release_guard_reader SET default_transaction_read_only=on;
ALTER ROLE release_guard_reader SET statement_timeout='5s';
ALTER ROLE release_guard_reader SET timezone='UTC';
CREATE SCHEMA release_guard AUTHORIZATION release_guard_owner;
GRANT USAGE ON SCHEMA public TO release_guard_owner;
GRANT SELECT (id,workspace_id,project_id,status,assignee_type,assignee_id,revision) ON public.issue TO release_guard_owner;
GRANT SELECT (id,workspace_id,lead_type,lead_id,visibility,archived_at) ON public.project TO release_guard_owner;
GRANT SELECT (id,issue_id,workspace_id,parent_id,author_type,author_id,source_task_id,type,created_at,updated_at,revision,deleted_at,content) ON public.comment TO release_guard_owner;
GRANT SELECT (id,issue_id,agent_id,status,started_at,completed_at) ON public.agent_task_queue TO release_guard_owner;
GRANT SELECT (token_hash,task_id,workspace_id,user_id,agent_id,expires_at) ON public.task_token TO release_guard_owner;
GRANT SELECT (id,issue_id,workspace_id,comment_id,url,size_bytes) ON public.attachment TO release_guard_owner;
GRANT SELECT (id,workspace_id,owner_id,archived_at) ON public.agent TO release_guard_owner;
GRANT SELECT (workspace_id,user_id) ON public.member TO release_guard_owner;
-- Row locks require an UPDATE privilege. Only the non-login definer has it.
GRANT UPDATE(id) ON public.issue,public.project,public.agent_task_queue,public.task_token,public.attachment,public.agent,public.member TO release_guard_owner;
SET LOCAL ROLE release_guard_owner;
ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC;
CREATE TABLE release_guard.origin (
 scope text PRIMARY KEY, config jsonb NOT NULL, issue_id uuid NOT NULL,
 started timestamptz NOT NULL,
 baseline_sha256 text NOT NULL, epoch uuid NOT NULL DEFAULT gen_random_uuid(),
 challenge uuid NOT NULL DEFAULT gen_random_uuid(),
 boot timestamptz NOT NULL DEFAULT pg_postmaster_start_time(),
 trigger_identity text NOT NULL, changes bigint NOT NULL DEFAULT 0, roots bigint NOT NULL, rows bigint NOT NULL,
 suspended boolean NOT NULL DEFAULT false, intact boolean NOT NULL DEFAULT true
);
-- No raw bodies in history. Even edits followed by reversions advance the journal.
CREATE TABLE release_guard.journal (
 scope text NOT NULL, seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, comment_id uuid NOT NULL,
 event text NOT NULL, prior jsonb, after_image jsonb
);
CREATE INDEX ON release_guard.journal(scope,comment_id,seq DESC);
CREATE INDEX release_guard_signals ON release_guard.journal(scope,seq) WHERE after_image->>'signals' IS NOT NULL;
CREATE TABLE release_guard.fault(issue_id uuid PRIMARY KEY, failed_at timestamptz DEFAULT clock_timestamp());
-- Independent operations review. Neither the service login nor task identities can attest.
CREATE TABLE release_guard.attestation (
 scope text NOT NULL, epoch uuid NOT NULL, challenge uuid NOT NULL, changes bigint NOT NULL,
 refs uuid[] NOT NULL CHECK(cardinality(refs)>0), evidence_id uuid NOT NULL,
 recorded_by name NOT NULL DEFAULT session_user, recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(scope,epoch,challenge,changes,refs)
);
CREATE TABLE release_guard.ticket (
 execution uuid PRIMARY KEY, secret_sha bytea NOT NULL, task_id uuid NOT NULL,
 decision_id text NOT NULL, refs uuid[] NOT NULL, version text NOT NULL, epoch uuid NOT NULL,
 expires_at timestamptz NOT NULL,
 scope text NOT NULL, snapshot_sha text NOT NULL, issued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 previous jsonb NOT NULL DEFAULT '[]', used_at timestamptz
);
-- This is the protected effect, not permission for an external side effect.
CREATE TABLE release_guard.execution (
 execution uuid PRIMARY KEY REFERENCES release_guard.ticket(execution), scope text NOT NULL,
 decision_id text NOT NULL, action text NOT NULL, purpose text NOT NULL, candidate text NOT NULL,
 actor jsonb NOT NULL, evidence jsonb NOT NULL, version text NOT NULL, committed_at timestamptz NOT NULL
);
CREATE INDEX ON release_guard.ticket(scope,decision_id,used_at,expires_at);
CREATE FUNCTION release_guard.image(c public.comment, cfg jsonb) RETURNS jsonb
LANGUAGE sql STABLE SET search_path=pg_catalog SET timezone='UTC' AS $$
 SELECT jsonb_build_object(
  'id',c.id,'workspace',c.workspace_id,'parent',c.parent_id,'revision',c.revision,
  'deleted',c.deleted_at,'source',c.source_task_id,'author',c.author_id,'kind',c.author_type,
  'type',c.type,'created',c.created_at,'updated',c.updated_at,
  'sha',encode(sha256(convert_to(c.content,'UTF8')),'hex'),
  'signals',CASE WHEN (cfg->'revokers') ? (c.author_type||':'||c.author_id::text)
    THEN CASE WHEN c.content ~* (cfg->>'withdrawal') THEN '["all"]'::jsonb
    ELSE (SELECT jsonb_agg(CASE
      WHEN (cfg->'stop') ? marker THEN 'all'
      WHEN starts_with(line,marker||' ') THEN btrim(substr(line,length(marker)+1))
      ELSE 'unknown' END ORDER BY n)
      FROM regexp_split_to_table(c.content,E'[\n\r\x0B\f\x1C-\x1E\u0085\u2028\u2029]') WITH ORDINALITY t(line,n)
      CROSS JOIN jsonb_array_elements_text((cfg->'stop') || (cfg->'targeted')) m(marker)
      WHERE starts_with(ltrim(line,E' \t'),marker))
  END END)
$$;
-- Compact edit evidence captured even before the first grant on an issue.
CREATE TABLE IF NOT EXISTS release_guard.reply_edit(
 id uuid, revision bigint, before_sha text NOT NULL, after_sha text NOT NULL,
 changed timestamptz NOT NULL, valid boolean NOT NULL, stopped boolean NOT NULL,
 PRIMARY KEY(id,revision)
);
CREATE FUNCTION release_guard.capture() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog SET lock_timeout='350ms' AS $$
DECLARE target uuid; r record;
 before_row jsonb;
 after_row jsonb;
 cid uuid;
BEGIN
 IF TG_OP='UPDATE' AND NEW.revision IS DISTINCT FROM OLD.revision
    AND (OLD.type='comment' OR NEW.type='comment') THEN
   INSERT INTO release_guard.reply_edit VALUES(NEW.id,NEW.revision,
     encode(sha256(convert_to(OLD.content,'UTF8')),'hex'),encode(sha256(convert_to(NEW.content,'UTF8')),'hex'),
     NEW.updated_at,NEW.revision=OLD.revision+1 AND NEW.updated_at>OLD.updated_at
       AND NEW.updated_at<=clock_timestamp() AND OLD.deleted_at IS NULL AND NEW.deleted_at IS NULL
       AND (NEW.id,NEW.workspace_id,NEW.issue_id,NEW.parent_id,NEW.author_id,NEW.author_type,NEW.source_task_id,NEW.type,NEW.created_at)
          IS NOT DISTINCT FROM
           (OLD.id,OLD.workspace_id,OLD.issue_id,OLD.parent_id,OLD.author_id,OLD.author_type,OLD.source_task_id,OLD.type,OLD.created_at),
     OLD.author_type='member' AND OLD.content ~ '(撤销|撤回|取消|暂停|暂缓|收回|别执行|不要执行|不同意|拒绝)')
   ON CONFLICT(id,revision) DO UPDATE SET valid=false;
 END IF;
 FOR r IN SELECT scope,config,issue_id FROM release_guard.origin
    WHERE issue_id IN (OLD.issue_id,NEW.issue_id) ORDER BY scope LOOP
 target := r.issue_id;
 before_row := NULL;
 after_row := NULL;
 IF OLD.issue_id=target THEN before_row := release_guard.image(OLD,r.config); END IF;
 IF NEW.issue_id=target THEN after_row := release_guard.image(NEW,r.config); END IF;
 cid := coalesce(NEW.id, OLD.id);
 UPDATE release_guard.origin SET changes=changes+1,
    challenge=CASE WHEN TG_OP='INSERT' AND NEW.author_type='agent'
       AND NEW.author_id=(r.config->>'agent')::uuid AND NEW.revision=1
       AND NEW.content=('/note'||chr(10)||chr(10)||'AUTHZ-NO-OBJECTION/1 '||r.scope||' '||challenge::text)
       THEN challenge ELSE gen_random_uuid() END,
    rows=rows+(after_row IS NOT NULL)::int-(before_row IS NOT NULL)::int,
    roots=roots+(after_row IS NOT NULL AND NEW.parent_id IS NULL)::int
               -(before_row IS NOT NULL AND OLD.parent_id IS NULL)::int,
    intact=intact AND (before_row IS NOT DISTINCT FROM
        (SELECT after_image FROM release_guard.journal WHERE scope=r.scope AND comment_id=cid ORDER BY seq DESC LIMIT 1))
        AND (OLD.id IS NULL OR NEW.id IS NULL OR OLD.id=NEW.id)
        AND (after_row IS NULL OR NEW.workspace_id=(r.config->>'workspace')::uuid)
        AND (after_row IS NULL OR NEW.parent_id IS NULL OR EXISTS
          (SELECT FROM public.comment WHERE id=NEW.parent_id AND issue_id=target))
        AND (before_row IS NULL OR after_row IS NULL OR OLD.parent_id IS NOT DISTINCT FROM NEW.parent_id)
        AND (TG_OP <> 'UPDATE' OR (before_row IS NOT NULL AND after_row IS NOT NULL)) WHERE scope=r.scope;
 IF NOT FOUND THEN RAISE EXCEPTION 'release_guard journal missing'; END IF;
 INSERT INTO release_guard.journal(scope,comment_id,event,prior,after_image) VALUES (r.scope,cid,TG_OP,before_row,after_row);
 END LOOP;
 RETURN NULL;
EXCEPTION WHEN OTHERS THEN
 -- Roll back this capture, preserve the native mutation and durably fail closed.
 INSERT INTO release_guard.fault(issue_id) SELECT DISTINCT id FROM unnest(ARRAY[OLD.issue_id,NEW.issue_id]) t(id) WHERE id IS NOT NULL ON CONFLICT DO NOTHING;
 IF NOT EXISTS(SELECT FROM release_guard.fault WHERE issue_id IN (OLD.issue_id,NEW.issue_id))
 THEN RAISE; END IF;
 RETURN NULL;
END $$;
-- A pre-request reminder hold is still a signal. Only its author and the
-- designated independent reviewer together can clarify it for ONE answer.
-- Do not use this for direct answers, edited records or actual work stops.
CREATE OR REPLACE FUNCTION release_guard.notice_clarified(j release_guard.journal)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT EXISTS (
   SELECT FROM release_guard.origin o
   JOIN public.comment c ON c.issue_id=o.issue_id AND c.id=j.comment_id
   JOIN public.comment q ON q.issue_id=o.issue_id AND q.id=(o.config->>'question')::uuid
   JOIN public.comment a ON a.issue_id=o.issue_id AND a.id=(o.config->>'authorization_source')::uuid
   JOIN public.comment n ON n.issue_id=o.issue_id AND n.parent_id=c.id
   JOIN public.comment r ON r.issue_id=o.issue_id AND r.author_type='agent'
       AND r.author_id::text=o.config->>'reviewer'
   JOIN public.agent_task_queue t ON t.id=r.source_task_id AND t.issue_id=o.issue_id AND t.agent_id=r.author_id
   JOIN public.agent reviewer ON reviewer.id=t.agent_id AND reviewer.workspace_id=c.workspace_id
   WHERE o.scope=j.scope AND j.event='baseline' AND j.after_image->'signals'='["all"]'::jsonb
     AND NOT (j.after_image ? 'stop_kind') AND o.config->>'auto_bound'='true'
     AND o.config->>'level'='2' AND o.config->>'adapter'='external_effect'
     AND c.workspace_id::text=o.config->>'workspace' AND c.author_type='member'
     AND c.author_id::text=o.config->>'approver' AND c.source_task_id IS NULL
     AND c.created_at<q.created_at AND q.created_at<a.created_at AND a.created_at<=o.started
     AND q.parent_id IS NULL AND a.parent_id=q.id AND a.author_type='member' AND a.author_id=c.author_id
     AND c.parent_id IS DISTINCT FROM q.id AND c.parent_id IS DISTINCT FROM a.id
     AND (c.parent_id IS NULL OR EXISTS (
       SELECT FROM public.comment parent
       WHERE parent.id=c.parent_id AND parent.issue_id=c.issue_id AND parent.workspace_id=c.workspace_id
         AND parent.parent_id IS NULL AND parent.type='comment' AND parent.revision=1
         AND parent.deleted_at IS NULL AND parent.content !~* 'AUTHZ-'))
     AND c.type='comment' AND q.type='comment' AND a.type='comment'
     AND q.workspace_id=c.workspace_id AND a.workspace_id=c.workspace_id
     AND c.revision=1 AND q.revision=1 AND a.revision=1 AND c.updated_at=c.created_at
     AND c.deleted_at IS NULL AND q.deleted_at IS NULL AND a.deleted_at IS NULL
     AND j.after_image->>'id'=c.id::text AND j.after_image->>'type'='comment'
     AND j.after_image->>'source' IS NULL AND j.after_image->>'deleted' IS NULL
     AND j.after_image->>'author'=c.author_id::text AND j.after_image->>'kind'='member'
     AND j.after_image->>'workspace'=c.workspace_id::text AND j.after_image->>'revision'='1'
     AND (j.after_image->>'parent') IS NOT DISTINCT FROM c.parent_id::text
     AND (j.after_image->>'created')::timestamptz=c.created_at
     AND (j.after_image->>'updated')::timestamptz=c.updated_at
     AND j.after_image->>'sha'=encode(sha256(convert_to(c.content,'UTF8')),'hex')
     -- Exactly one complete reminder clause, no additional stop language or protocol markers.
     AND c.content ~ '(^|[。；，,！;[:space:]])(暂停|暂缓|停止)(提醒(公子|本人|成员|审批人)?(作答|答复|回复)|发送作答提醒)([。；！;![:space:]]|$)'
     AND regexp_replace(c.content,'(暂停|暂缓|停止)(提醒(公子|本人|成员|审批人)?(作答|答复|回复)|发送作答提醒)','')
         !~* 'AUTHZ-|撤|停|暂|暫|断|斷|止|收回|取消|作废|拒绝|否决|不同意|不批准|不许|不要|先别|不得|勿|别再|搁置|不再|不予|不执行|不开工|不启动|不办理|hold|pause|stop|revoke|cancel'
     AND n.workspace_id=c.workspace_id AND n.author_type='member' AND n.author_id=c.author_id
     AND n.source_task_id IS NULL AND n.created_at>o.started AND n.type='comment'
     AND n.revision=1 AND n.deleted_at IS NULL AND n.updated_at=n.created_at
     AND n.content=concat('/note',chr(10),chr(10),'AUTHZ-NOTICE-ONLY/1 ',o.scope,' ',c.id,' ',j.after_image->>'sha',
                         chr(10),'原指令仅针对作答提醒，不涉及业务执行或授权变更。')
     AND r.workspace_id=c.workspace_id AND r.type='comment' AND r.revision=1 AND r.deleted_at IS NULL
     AND r.updated_at=r.created_at AND r.author_id<>c.author_id AND r.author_id::text<>o.config->>'agent'
     AND reviewer.archived_at IS NULL AND t.status='completed' AND t.started_at>n.created_at
     AND r.created_at BETWEEN t.started_at AND t.completed_at
     AND r.content=concat('/note',chr(10),chr(10),'AUTHZ-NOTICE-REVIEW/1 ',o.scope,' ',c.id,' ',j.after_image->>'sha',' ',n.id)
     AND NOT EXISTS (SELECT FROM release_guard.journal h WHERE h.scope=j.scope
       AND h.comment_id IN(c.id,n.id,r.id) AND h.event NOT IN ('baseline','INSERT'))
     AND (SELECT count(DISTINCT h.comment_id) FROM release_guard.journal h
       WHERE h.scope=j.scope AND h.event='INSERT' AND h.comment_id IN (n.id,r.id))=2
 )
$$;
REVOKE ALL ON FUNCTION release_guard.notice_clarified(release_guard.journal) FROM PUBLIC;

-- Administrative pins are inert without both native attestations. A pin binds
-- a reviewed list of event IDs and content hashes, never a time interval.
CREATE TABLE IF NOT EXISTS release_guard.scope_manifest(
 scope text PRIMARY KEY REFERENCES release_guard.origin(scope),
 manifest_sha text NOT NULL CHECK(manifest_sha ~ '^[0-9a-f]{64}$')
);
REVOKE ALL ON release_guard.scope_manifest FROM PUBLIC;

CREATE OR REPLACE FUNCTION release_guard.scope_clarified(j release_guard.journal)
RETURNS boolean LANGUAGE plpgsql STABLE SET search_path=pg_catalog AS $$
DECLARE pin text; cfg jsonb; src record; topic uuid; board uuid; header text; label text;
BEGIN
 IF j.event NOT IN ('baseline','INSERT') OR j.after_image ? 'stop_kind'
    OR j.after_image->'signals' IS DISTINCT FROM '["all"]'::jsonb THEN RETURN false; END IF;
 SELECT m.manifest_sha,o.config,o.issue_id INTO pin,cfg,board
 FROM release_guard.scope_manifest m JOIN release_guard.origin o USING(scope)
 WHERE m.scope=j.scope AND o.intact AND NOT o.suspended
   AND o.config @> '{"auto_bound":true,"level":2,"adapter":"external_effect","action":"artifact.freeze",
                     "purpose":"internal_script_freeze","max_uses":1}'::jsonb
   AND jsonb_array_length(o.config->'executions')=1;
 IF NOT FOUND THEN RETURN false; END IF;
 topic:=(cfg->>'question')::uuid;
 SELECT c.id,c.workspace_id,c.issue_id,c.parent_id,c.author_type,c.author_id,c.source_task_id,
        c.type,c.created_at,c.updated_at,c.revision,c.deleted_at,c.content INTO src
 FROM public.comment c WHERE c.id=j.comment_id AND c.issue_id=board AND c.workspace_id=(cfg->>'workspace')::uuid
   AND c.revision=1 AND c.updated_at=c.created_at AND c.deleted_at IS NULL AND c.type='comment'
   AND c.id NOT IN (topic,(cfg->>'authorization_source')::uuid)
   AND c.content !~* 'AUTHZ-|QUALIFICATION-REVIEW|VOICE-STOP|全卡暂停|整卡暂停|停止执行|停止冻结|暂停冻结|撤销授权|取消授权|撤销本次'
   AND encode(sha256(convert_to(c.content,'UTF8')),'hex')=j.after_image->>'sha'
   AND ( (c.author_type='member' AND c.author_id=(cfg->>'approver')::uuid AND c.source_task_id IS NULL
          AND c.parent_id IS DISTINCT FROM topic AND c.parent_id IS DISTINCT FROM (cfg->>'authorization_source')::uuid)
      OR (c.author_type='agent' AND c.author_id=(cfg->>'agent')::uuid AND EXISTS (
           SELECT FROM public.agent_task_queue t WHERE t.id=c.source_task_id AND t.agent_id=c.author_id
            AND t.issue_id=board AND t.status='completed' AND c.created_at BETWEEN t.started_at AND t.completed_at)));
 IF NOT FOUND THEN RETURN false; END IF;
 -- Only a conditional expiry clause may postdate the question. Never let an
 -- unrelated historical hold or a conditional phrase mask another withdrawal.
 -- A separate, immutable two-event addendum to an already spent freeze.
 -- Keep the original manifest for every other row. Both events must still
 -- match; the normal dual attestation below is mandatory for each event.
 IF j.scope='native_01a298a3479573dd9455ea88eabb5c2b' AND j.seq IN (3096,3097) THEN
   IF board IS DISTINCT FROM '01a290b1-99ac-7d23-8792-e895d62f0053'::uuid
      OR cfg->'executions' IS DISTINCT FROM '["9075a47b-e8cb-5e2b-9fbb-814edc1d72c2"]'::jsonb
      OR j.event IS DISTINCT FROM 'INSERT'
      OR NOT EXISTS (
       SELECT FROM release_guard.ticket b
       JOIN release_guard.execution e USING(execution,scope)
       JOIN release_guard.writer_report w USING(execution,task_id)
       JOIN release_guard.journal x ON x.scope=b.scope AND x.seq=3096 AND x.event='INSERT'
       JOIN release_guard.journal y ON y.scope=b.scope AND y.seq=3097 AND y.event='INSERT'
       JOIN public.comment q ON q.id=x.comment_id AND q.issue_id=board
       JOIN public.comment a ON a.id=y.comment_id AND a.issue_id=board AND a.parent_id=q.id
       JOIN public.agent_task_queue u ON u.id=q.source_task_id AND u.agent_id=q.author_id AND u.issue_id=board
       WHERE b.scope=j.scope AND b.execution=(cfg#>>'{executions,0}')::uuid
         AND b.used_at IS NOT NULL AND b.used_at<q.created_at AND q.created_at<a.created_at
         AND e.action='artifact.freeze' AND e.purpose='internal_script_freeze'
         AND q.id='01a298ed-1ec4-71e1-8ec9-07d3c55cbf80' AND a.id='01a298ee-5ef6-78e1-ab04-35f17c7776bb'
         AND q.workspace_id=(cfg->>'workspace')::uuid AND a.workspace_id=q.workspace_id
         AND q.author_type='agent' AND q.author_id=(cfg->>'agent')::uuid
         AND u.status='completed' AND q.created_at BETWEEN u.started_at AND u.completed_at
         AND a.author_type='member' AND a.author_id=(cfg->>'approver')::uuid AND a.source_task_id IS NULL
         AND q.revision=1 AND a.revision=1 AND q.deleted_at IS NULL AND a.deleted_at IS NULL
         AND q.type='comment' AND a.type='comment' AND q.updated_at=q.created_at AND a.updated_at=a.created_at
         AND x.after_image->>'sha'='47a156ac9122cee1b3f59167e6fe7de6396832512b49859b0ca6d809cbc6eed2'
         AND y.after_image->>'sha'='b72c7ac646216a89c6f04a98956a648cd9d62e8bb7c509404c36ee8c61d32fce'
         AND encode(sha256(convert_to(q.content,'UTF8')),'hex')=x.after_image->>'sha'
         AND encode(sha256(convert_to(a.content,'UTF8')),'hex')=y.after_image->>'sha'
         AND x.after_image->'signals'='["all"]'::jsonb AND y.after_image->'signals'='["all"]'::jsonb
         AND NOT (x.after_image ? 'stop_kind') AND NOT (y.after_image ? 'stop_kind')
         AND x.after_image->>'source'=q.source_task_id::text AND y.after_image->>'source' IS NULL
         AND x.after_image->>'author'=q.author_id::text AND y.after_image->>'author'=a.author_id::text
         AND (x.after_image->>'parent') IS NOT DISTINCT FROM q.parent_id::text
         AND y.after_image->>'parent'=a.parent_id::text
         AND NOT EXISTS(SELECT FROM release_guard.journal z WHERE z.scope=j.scope
                        AND z.comment_id IN (q.id,a.id) AND z.seq NOT IN (3096,3097))
      ) THEN RETURN false; END IF;
   pin:='73c9f64a65939db8b9e979ffd432fb789b4f0cda3dc6b4ea4eebf32f3b0c9c47';
   label:='condition';
 ELSIF src.content ~ '撤销即停([。！；，,;[:space:]]|$)'
    AND replace(src.content,'撤销即停','') !~* (cfg->>'withdrawal') THEN
   label:='condition';
 ELSIF j.event='baseline' AND EXISTS(SELECT FROM public.comment q WHERE q.id=topic
        AND q.issue_id=board AND src.created_at<q.created_at)
    AND src.content !~ '(暂停|取消|暂缓|终止|作废|不同意|撤回|收回|撤销)(本次|本卡|该授权|此授权|台本|原题|全部|执行|脚本|制作|录音|冻结|授权|许可|签票|一切)'
    AND src.content ~ '撤销、[^。；]{1,55}即停|不同意则|取消[^。；]{1,35}(等待|查漏|只等)|取消(等待|只等)|暂停(此支|查源|[[:space:]]+[A-Za-z]+[[:space:]]+直调)' THEN
   label:='other';
 ELSE RETURN false;
 END IF;
 header:=concat('/note',chr(10),chr(10),'AUTHZ-SCOPE-CHECK/1 ',j.scope,' ',cfg#>>'{executions,0}',chr(10));
 RETURN EXISTS(
   SELECT FROM public.comment n
   JOIN public.comment r ON r.parent_id=n.id AND r.issue_id=board AND r.workspace_id=n.workspace_id
   JOIN public.agent_task_queue t ON t.id=r.source_task_id AND t.agent_id=r.author_id AND t.issue_id=board
   JOIN public.agent g ON g.id=t.agent_id AND g.workspace_id=n.workspace_id AND g.archived_at IS NULL
   WHERE n.issue_id=board AND n.workspace_id=src.workspace_id AND n.parent_id IS NULL
     AND n.author_type='member' AND n.author_id=(cfg->>'approver')::uuid AND n.source_task_id IS NULL
     AND n.type='comment' AND n.revision=1 AND n.updated_at=n.created_at AND n.deleted_at IS NULL
     AND n.created_at>src.created_at AND starts_with(n.content,header)
     AND encode(sha256(convert_to(n.content,'UTF8')),'hex')=pin
     AND concat(j.seq,' ',src.id,' ',j.after_image->>'sha',' ',label)=ANY(string_to_array(n.content,chr(10)))
     AND r.author_type='agent' AND r.author_id=(cfg->>'reviewer')::uuid AND r.author_id<>(cfg->>'agent')::uuid
     AND r.author_id<>n.author_id AND r.type='comment' AND r.revision=1 AND r.deleted_at IS NULL
     AND r.updated_at=r.created_at AND t.status='completed' AND t.started_at>n.created_at
     AND r.created_at BETWEEN t.started_at AND t.completed_at
     AND r.content=concat('/note',chr(10),chr(10),'AUTHZ-SCOPE-REVIEW/1 ',j.scope,' ',n.id,' ',pin)
     AND EXISTS(SELECT FROM release_guard.journal h WHERE h.scope=j.scope AND h.comment_id=n.id
                AND h.event='INSERT' AND h.seq>j.seq)
     AND EXISTS(SELECT FROM release_guard.journal h WHERE h.scope=j.scope AND h.comment_id=r.id
                AND h.event='INSERT' AND h.seq>j.seq)
     AND NOT EXISTS(SELECT FROM release_guard.journal h WHERE h.scope=j.scope
                    AND h.comment_id IN (src.id,n.id,r.id) AND h.event NOT IN ('baseline','INSERT'))
 );
END $$;
REVOKE ALL ON FUNCTION release_guard.scope_clarified(release_guard.journal) FROM PUBLIC;

-- One immutable admin pin per event. Only the original two authors may
-- attest. The whole batch must remain verifiable at each read.
CREATE TABLE IF NOT EXISTS release_guard.spent_context(
 scope text NOT NULL, execution uuid NOT NULL, seq bigint NOT NULL REFERENCES release_guard.journal(seq),
 pin text NOT NULL, member_note uuid NOT NULL, review_note uuid NOT NULL,
 PRIMARY KEY(scope,execution,seq), UNIQUE(scope,seq)
);
REVOKE ALL ON release_guard.spent_context FROM PUBLIC;

CREATE OR REPLACE FUNCTION release_guard.spent_clarified(j release_guard.journal)
RETURNS boolean LANGUAGE plpgsql STABLE SET search_path=pg_catalog AS $$
DECLARE
 b release_guard.spent_context; cfg jsonb; board uuid; wtime timestamptz; item record;
 body text; residual text; last_stamp timestamptz; last_seq bigint;
BEGIN
 SELECT * INTO b FROM release_guard.spent_context WHERE scope=j.scope AND seq=j.seq;
 IF NOT FOUND THEN RETURN false; END IF;
 SELECT o.config,o.issue_id,w.reported_at INTO cfg,board,wtime
 FROM release_guard.origin o JOIN release_guard.ticket t USING(scope)
 JOIN release_guard.execution e USING(scope,execution)
 JOIN release_guard.writer_report w USING(execution,task_id)
 JOIN public.agent g ON g.id=(o.config->>'agent')::uuid AND g.workspace_id=(o.config->>'workspace')::uuid
 WHERE o.scope=b.scope AND t.execution=b.execution AND o.intact AND NOT o.suspended
   AND o.config @> '{"auto_bound":true,"level":2,"adapter":"external_effect","action":"artifact.freeze",
                     "purpose":"internal_script_freeze","max_uses":1}'::jsonb
   AND o.config->'executions'=jsonb_build_array(b.execution)
   AND o.config->>'reviewer'<>o.config->>'agent' AND o.config->>'reviewer'<>o.config->>'approver'
   AND o.config->>'agent'<>o.config->>'approver' AND g.archived_at IS NULL
   AND t.used_at IS NOT NULL AND t.used_at<=w.reported_at
   AND e.actor->>'agent'=g.id::text AND e.actor->>'task'=t.task_id::text
   AND e.action='artifact.freeze' AND e.purpose='internal_script_freeze'
   AND e.candidate=o.config->>'candidate' AND e.decision_id=t.decision_id
   AND NOT EXISTS (SELECT FROM release_guard.fault WHERE issue_id=o.issue_id);
 IF NOT FOUND OR release_guard.native_authority(cfg) IS NOT TRUE THEN RETURN false; END IF;
 body:=concat('/note',chr(10),chr(10),'AUTHZ-SPENT-CHECK/1 ',b.scope,' ',b.execution);
 FOR item IN
   SELECT x.seq,x.comment_id,x.after_image AS a,c.content,c.created_at
   FROM release_guard.spent_context m JOIN release_guard.journal x USING(scope,seq)
   JOIN public.comment c ON c.id=x.comment_id AND c.issue_id=board AND c.workspace_id=(cfg->>'workspace')::uuid
   JOIN public.agent_task_queue t ON t.id=c.source_task_id AND t.agent_id=c.author_id AND t.issue_id=board
   WHERE m.scope=b.scope AND m.pin=b.pin AND m.execution=b.execution
     AND m.member_note=b.member_note AND m.review_note=b.review_note AND x.event='INSERT'
     AND x.after_image->'signals'='["all"]'::jsonb AND NOT (x.after_image ? 'stop_kind')
     AND c.type='comment' AND c.revision=1 AND c.updated_at=c.created_at AND c.deleted_at IS NULL
     AND c.author_type='agent' AND c.author_id::text=cfg->>'agent' AND c.created_at>wtime
     AND c.parent_id IS NOT NULL AND c.parent_id::text NOT IN (cfg->>'question',cfg->>'authorization_source')
     AND t.status='completed' AND c.created_at BETWEEN t.started_at AND t.completed_at
     AND x.after_image->>'author'=c.author_id::text AND x.after_image->>'source'=t.id::text
     AND x.after_image->>'parent'=c.parent_id::text
     AND x.after_image->>'sha'=encode(sha256(convert_to(c.content,'UTF8')),'hex')
     AND NOT EXISTS(SELECT FROM release_guard.journal z WHERE z.scope=b.scope
                    AND z.comment_id=c.id AND z.seq<>x.seq)
   ORDER BY x.seq
 LOOP
   -- A keyword match can mask a structured stop in the same comment.
   IF item.content ~* 'AUTHZ-|(^|[[:cntrl:]\u0085\u2028\u2029])[[:space:]]*VOICE-STOP/'
      OR EXISTS(SELECT FROM jsonb_array_elements_text((cfg->'stop')||(cfg->'targeted')) a(marker)
                WHERE strpos(item.content,a.marker)>0) THEN RETURN false; END IF;
   -- Closed, punctuated reporting clauses only. Never discard arbitrary text.
   residual:=regexp_replace(item.content,
     '([。；，])撤回(的是)?额外(权属)?文书(要求|门槛)(未撤销声线采用)?([。；，])','\1\6','g');
   residual:=regexp_replace(residual,'([。；，[:space:]])撤销即停([。！；，[:space:]]|$)','\1\2','g');
   IF residual=item.content OR residual ~* (cfg->>'withdrawal')
      OR regexp_replace(residual,'时效与撤销，|。没有撤销、替换或扩大原 F。|错窗拒绝、','。','g')
         ~ '先停|请停|叫停|停办|停做|立即停|(撤回|取消|停止|终止|作废|不同意|不要执行|先别执行|收回|暂缓|拒绝|暂停|撤销)([。！；，、!?.,;[:space:]]|$)'
      OR residual ~ '(撤回|取消|停止|终止|作废|不同意|不要执行|先别执行|收回|暂缓|拒绝|暂停|撤销)(原?[Ff]|该|此|全部|本次|本卡|原题|原批|原授权|授权|脚本|台本|冻结|任务|执行|录音|许可|生产|制作)'
   THEN RETURN false; END IF;
   body:=concat(body,chr(10),item.seq,' ',item.comment_id,' ',item.a->>'sha',' context');
   last_stamp:=greatest(last_stamp,item.created_at);
   last_seq:=item.seq;
 END LOOP;
 IF last_seq IS NULL OR encode(sha256(convert_to(body,'UTF8')),'hex')<>b.pin THEN RETURN false; END IF;
 RETURN EXISTS(
  SELECT FROM public.comment n JOIN public.comment r ON r.parent_id=n.id AND r.issue_id=n.issue_id
   JOIN public.agent_task_queue t ON t.id=r.source_task_id AND t.issue_id=board AND t.agent_id=r.author_id
   JOIN release_guard.journal jn ON jn.scope=b.scope AND jn.comment_id=n.id
   JOIN release_guard.journal jr ON jr.scope=b.scope AND jr.comment_id=r.id
  WHERE n.id=b.member_note AND n.issue_id=board AND n.workspace_id=(cfg->>'workspace')::uuid
   AND r.id=b.review_note AND r.workspace_id=n.workspace_id AND n.parent_id IS NULL
   AND n.type='comment' AND n.author_type='member' AND n.author_id::text=cfg->>'approver'
   AND n.source_task_id IS NULL AND n.content=body AND n.revision=1 AND n.deleted_at IS NULL
   AND n.created_at=n.updated_at AND n.created_at>last_stamp
   AND r.type='comment' AND r.author_type='agent' AND r.author_id::text=cfg->>'reviewer'
   AND r.revision=1 AND r.deleted_at IS NULL AND r.created_at=r.updated_at
   AND r.content=concat('/note',chr(10),chr(10),'AUTHZ-SPENT-REVIEW/1 ',b.scope,' ',n.id,' ',b.pin)
   AND t.status='completed' AND t.started_at>n.created_at AND r.created_at BETWEEN t.started_at AND t.completed_at
   AND jn.event='INSERT' AND jr.event='INSERT' AND jn.seq>last_seq AND jr.seq>jn.seq
   AND jn.after_image->>'sha'=b.pin AND jr.after_image->>'sha'=encode(sha256(convert_to(r.content,'UTF8')),'hex')
   AND NOT EXISTS(SELECT FROM release_guard.journal h WHERE h.scope=b.scope
                  AND h.comment_id IN (n.id,r.id) AND h.seq NOT IN (jn.seq,jr.seq)));
END $$;
REVOKE ALL ON FUNCTION release_guard.spent_clarified(release_guard.journal) FROM PUBLIC;

-- CLOU-179: two independent, single-use scopes. A decision on one cannot
-- settle the other. These historical facts never enable the retired route.
CREATE OR REPLACE FUNCTION release_guard.t001_boundary(j release_guard.journal)
RETURNS boolean LANGUAGE plpgsql STABLE SET search_path=pg_catalog SET timezone='UTC' AS $$
DECLARE
 board constant uuid := '01a29102-9ef6-7976-830f-79c2f0d475af';
 ws constant uuid := 'e25be43b-82b6-419d-9085-bb5c5700b1af';
 writer constant uuid := '5e95d31e-f625-4197-be12-71920608e4ed';
 approver constant uuid := 'e4bbeb4b-52ec-44bd-94c1-0795c376ed05';
 reviewer constant uuid := '93625c68-ff37-4f69-bc21-5d1c093b9581';
 qid uuid; aid uuid; op text; execution_id uuid; question_sha text;
 process_note constant uuid := '01a29d37-29dc-7289-9662-7e518cec357b';
 process_time constant timestamptz := timestamptz '2026-12-22 10:06:07.836209+00';
 coverage boolean := false; boundary_time timestamptz := process_time;
 asked timestamptz; answered timestamptz; manifest text; header text;
BEGIN
 IF j.after_image ? 'stop_kind'
    OR j.after_image->'signals' IS DISTINCT FROM '["all"]'::jsonb THEN RETURN false; END IF;
 CASE j.scope
 WHEN 'native_01a29cd901f47700b24cf8abd0c80326' THEN
   qid:='01a29ccf-e83d-76c0-948b-545644402466'; aid:='01a29cd9-01f4-7700-b24c-f8abd0c80326';
   op:='recording.claim'; execution_id:='26fc3545-3233-57d6-b6f6-716004b6a751';
   question_sha:='1761095b6ead2ba10d93e0e0e0ec92a14d0ea33f1d2f10b68c17a8c85cde2a8e';
 WHEN 'native_01a29cd903b87b9397c9bbb2728d3221' THEN
   qid:='01a29ccf-eb29-7f15-b381-bc48aa58836a'; aid:='01a29cd9-03b8-7b93-97c9-bbb2728d3221';
   op:='recording.produce'; execution_id:='d2e8b55f-2d08-535c-a14b-9b45dd60ca53';
   question_sha:='508a17224aaa172117915f01ac18c01a25feed9517ee38059e3dda8ebfe2d571';
 ELSE RETURN false;
 END CASE;
 SELECT q.created_at,a.created_at INTO asked,answered
 FROM release_guard.origin o JOIN public.comment q ON q.id=qid JOIN public.comment a ON a.id=aid
 WHERE o.scope=j.scope AND o.issue_id=board AND o.intact AND NOT o.suspended
   AND o.config @> jsonb_build_object('id',j.scope,'action',op,'authorization_source',aid,'question',qid,
       'workspace',ws,'project','be3d81b3-9bbd-4b58-98f6-6180911cea96','issue',board,'agent',writer,
       'approver',approver,'reviewer',reviewer,'purpose','episode_first_take','max_uses',1,'level',2,
       'adapter','external_effect','auto_bound',true,'valid_from','2026-12-21T14:08:08Z',
       'valid_until','2027-01-03T03:41:00Z')
   AND o.config->'executions'=jsonb_build_array(execution_id)
   AND o.config->>'candidate'=encode(sha256(convert_to(jsonb_build_array(execution_id)::text,'UTF8')),'hex')
   AND q.issue_id=board AND a.issue_id=board AND q.workspace_id=ws AND a.workspace_id=ws
   AND q.author_type='member' AND a.author_type='member' AND q.author_id=approver AND a.author_id=approver
   AND q.type='comment' AND a.type='comment' AND q.parent_id IS NULL AND a.parent_id=qid
   AND q.source_task_id IS NULL AND a.source_task_id IS NULL AND q.revision=1 AND a.revision=1
   AND q.deleted_at IS NULL AND a.deleted_at IS NULL AND q.created_at<a.created_at AND a.created_at<=o.started
   AND encode(sha256(convert_to(q.content,'UTF8')),'hex')=question_sha AND a.content='同意'
   AND release_guard.native_authority(o.config);
 IF NOT FOUND THEN RETURN false; END IF;

 -- A later, completed review closes only its own prior coverage hold.
 -- The two native scopes have separate, immutable INSERT events.
 IF j.seq=(CASE WHEN op='recording.claim' THEN 3812 ELSE 3813 END)
    AND j.comment_id='01a29ddd-8c39-756b-bbbf-5a1119f6a589' AND j.event='INSERT' THEN
   WITH pins(base,id,parent,run,author,sha) AS (VALUES
     (3812,'01a29ddd-8c39-756b-bbbf-5a1119f6a589'::uuid,'01a29ddd-061c-7774-93ea-49b512c315f2'::uuid,'01a29ddd-0639-7e25-a9a1-e7b0b7830525'::uuid,
      '93625c68-ff37-4f69-bc21-5d1c093b9581'::uuid,'cd30dac781ed0c522e4de4e04f8272f8f6cbdc69ff889a8be2817c6b90f8799b'),
     (3816,'01a29dde-9ae7-7eae-ae24-b17375423a85'::uuid,'01a29dde-04e1-787e-919b-153e3fad7016'::uuid,'01a29dde-050e-72a1-9a9a-750f0fa8a99f'::uuid,
      '93625c68-ff37-4f69-bc21-5d1c093b9581'::uuid,'2de7fe24a4c9341b8ca5dd91380aeffed77eb7d50658e26b6ecd15d4d62b3ca8'),
     (3818,'01a29ddf-076a-7e94-84a5-f648bb08096d'::uuid,'01a29dde-9ae7-7eae-ae24-b17375423a85'::uuid,'01a29dde-9b18-7c96-b836-f069c268e884'::uuid,
      '24b84d8a-54b6-4a42-8bf1-221ee61930cd'::uuid,'1520406abc627e95f2a9a376bb60b94cb86edbd1cec7e93b98811b37cd0adbef'),
     (3824,'01a29de0-2736-77f5-90cf-b9d020131de7'::uuid,'01a29ddf-9bfc-7f1e-bb45-9f02fa800557'::uuid,'01a29ddf-9c27-7de0-8b84-e524a171b3fb'::uuid,
      '93625c68-ff37-4f69-bc21-5d1c093b9581'::uuid,'59edd381af731a44ad6847fcc5362a702c58897d29cb35712710b0d7b8c327fd'),
     (3826,'01a29de0-67cd-7395-9694-d0bc97644661'::uuid,'01a29de0-2736-77f5-90cf-b9d020131de7'::uuid,'01a29de0-274e-77ba-a9e3-1b472e144e5e'::uuid,
      '24b84d8a-54b6-4a42-8bf1-221ee61930cd'::uuid,'7e75d7665b4b1671be2bf75a106e7ea015a6423a48b6c14c355d39fafcfbc6ae')),
   checked AS (
     SELECT p.base,c.created_at,lag(c.created_at) OVER (ORDER BY p.base) AS previous_at
     FROM pins p JOIN public.comment c ON c.id=p.id
     JOIN public.agent_task_queue t ON t.id=p.run AND t.agent_id=p.author AND t.issue_id=board
     JOIN release_guard.journal h ON h.scope=j.scope AND h.comment_id=p.id
     WHERE c.issue_id=board AND c.workspace_id=ws AND c.type='comment' AND c.revision=1
       AND c.author_type='agent' AND c.author_id=p.author AND c.source_task_id=p.run AND c.parent_id=p.parent
       AND c.deleted_at IS NULL AND c.created_at=c.updated_at AND c.created_at>answered
       AND t.status='completed' AND c.created_at BETWEEN t.started_at AND t.completed_at
       AND encode(sha256(convert_to(c.content,'UTF8')),'hex')=p.sha
       AND h.event='INSERT' AND h.seq=p.base+(CASE WHEN op='recording.claim' THEN 0 ELSE 1 END)
       AND (p.base<>3812 OR h.after_image=j.after_image)
       AND h.after_image IS NOT DISTINCT FROM jsonb_build_object(
         'id',c.id,'workspace',c.workspace_id,'parent',c.parent_id,'revision',c.revision,
         'deleted',c.deleted_at,'source',c.source_task_id,'author',c.author_id,'kind',c.author_type,
         'type',c.type,'created',c.created_at,'updated',c.updated_at,'sha',p.sha,
         'signals',CASE WHEN p.base=3812 THEN '["all"]'::jsonb END)
       AND NOT EXISTS(SELECT FROM release_guard.journal x WHERE x.scope=h.scope AND x.comment_id=p.id AND x.seq<>h.seq))
   SELECT max(created_at) INTO boundary_time FROM checked
    HAVING count(*)=5 AND count(DISTINCT base)=5 AND bool_and(previous_at IS NULL OR previous_at<created_at);
   IF boundary_time IS NULL THEN RETURN false; END IF;
   coverage:=true;
   manifest:=$coverage$受托逐项核证 T001_000_089，限8915907753f78772版原交接各至多一次。原审 01a29ddd-8c39-756b-bbbf-5a1119f6a589 cd30dac781ed0c522e4de4e04f8272f8f6cbdc69ff889a8be2817c6b90f8799b 当时审查未完，条件当时有效。后续同版已补齐，仅解除该项审查未完条件。其余限制及实耗不变。
01a29dde-9ae7-7eae-ae24-b17375423a85 01a29ddf-076a-7e94-84a5-f648bb08096d 01a29de0-2736-77f5-90cf-b9d020131de7 01a29de0-67cd-7395-9694-d0bc97644661
3812 recording.claim native_01a29cd901f47700b24cf8abd0c80326 26fc3545-3233-57d6-b6f6-716004b6a751
3813 recording.produce native_01a29cd903b87b9397c9bbb2728d3221 d2e8b55f-2d08-535c-a14b-9b45dd60ca53$coverage$;
 ELSE
 -- Require the entire four-item set in this scope, including the original
 -- parent and native source identities. Do not infer coverage from a seq range.
 WITH pins(id,parent,author,run,sha,meaning) AS (VALUES
   ('01a2981e-282e-721b-bfcf-7ec7e0a6b442'::uuid,'01a2981b-a140-73bc-881e-fb1d49bc5a7a'::uuid,
    writer,'01a2981d-91de-72eb-86a6-f482aeb09517'::uuid,
    'eb2c200b317173f14a4d676cd13086d7ca21a4a1568193f07dc836da5e8b2424','prior-command-failed'),
   ('01a29bca-4faf-7462-9f56-ab454634f22d','01a29bc7-f348-78ad-a7b6-c2bc13607fa8',
    approver,NULL,'1d0ea80f97c71ab664f3878c7810726ac80405889a2564c3b6f19ffc15fbedb3','B-and-legacy-remain-disabled'),
   ('01a29bfe-a147-7c76-96a1-b2158a2eb70c','01a29bfe-3b9e-70d4-94c1-4c799a779531',
    reviewer,'01a29bfe-3bca-7651-89d8-d9edc97bf2bc',
    'ea27897d028d5e26f8a825d4944d63477709cb78ddef83a6c7360f4ae9e8ff43','service-lifecycle-description'),
   (process_note,'01a29d2f-74ea-77e3-98e9-229cddc37b7c',approver,NULL,
    '13a0f07714cf7a81e8962bd4bdc0ab02654246941402973f7a757d1583162013','simulation-prerequisite-only'))
 SELECT string_agg(p.id::text||' '||p.sha||' '||p.meaning,chr(10) ORDER BY p.id) INTO manifest
 FROM pins p JOIN public.comment c ON c.id=p.id
 JOIN release_guard.journal h ON h.scope=j.scope AND h.comment_id=p.id
 WHERE c.issue_id=board AND c.workspace_id=ws AND c.type='comment' AND c.parent_id=p.parent
   AND c.revision=1 AND c.created_at=c.updated_at AND c.deleted_at IS NULL
   AND CASE WHEN p.id=process_note THEN
         c.created_at=process_time AND process_time>answered
         AND CASE op WHEN 'recording.claim' THEN h.seq=3434 AND h.event='INSERT'
                     WHEN 'recording.produce' THEN h.event='baseline' ELSE false END
       ELSE c.created_at<asked AND h.event='baseline' END
   AND c.author_id=p.author AND c.source_task_id IS NOT DISTINCT FROM p.run
   AND ((p.run IS NULL AND c.author_type='member') OR (c.author_type='agent' AND EXISTS (
     SELECT FROM public.agent_task_queue t WHERE t.id=p.run AND t.issue_id=board
       AND t.agent_id=p.author AND t.status='completed' AND t.completed_at<asked
       -- Only this archived command report was stored after its Run completed.
       -- Pin the exact three UTC timestamps, never grant a general grace period.
       AND CASE WHEN p.author=writer THEN
         t.started_at=timestamptz '2026-12-21 10:20:05.975841+00'
         AND t.completed_at=timestamptz '2026-12-21 10:20:42.919369+00'
         AND c.created_at=timestamptz '2026-12-21 10:20:42.926310+00'
       ELSE c.created_at BETWEEN t.started_at AND t.completed_at END)))
   -- The snapshot owner can read only the enumerated comment columns.
   AND encode(sha256(convert_to(c.content,'UTF8')),'hex')=p.sha
   AND h.after_image IS NOT DISTINCT FROM jsonb_build_object(
       'id',c.id,'workspace',c.workspace_id,'parent',c.parent_id,'revision',c.revision,
       'deleted',c.deleted_at,'source',c.source_task_id,'author',c.author_id,'kind',c.author_type,
       'type',c.type,'created',c.created_at,'updated',c.updated_at,'sha',p.sha,'signals','["all"]'::jsonb)
   AND NOT EXISTS(SELECT FROM release_guard.journal x WHERE x.scope=h.scope AND x.comment_id=p.id AND x.seq<>h.seq)
 HAVING count(*)=4 AND count(DISTINCT p.id)=4 AND bool_or(h.event=j.event AND h.seq=j.seq AND h.comment_id=j.comment_id AND h.after_image=j.after_image);
 IF manifest IS NULL THEN RETURN false; END IF;
 header:=j.scope||' '||execution_id||' T001_000_089 new-route-only';
 END IF;
 RETURN (SELECT count(*)=1 FROM public.comment n
   JOIN public.comment r ON r.parent_id=n.id
   JOIN public.agent_task_queue t ON t.id=r.source_task_id AND t.agent_id=reviewer AND t.issue_id=board
   WHERE n.issue_id=board AND r.issue_id=board AND n.workspace_id=ws AND r.workspace_id=ws
     AND n.parent_id IS NULL AND n.author_type='member' AND n.author_id=approver AND n.source_task_id IS NULL
     AND r.author_type='agent' AND r.author_id=reviewer AND t.status='completed'
     AND n.type='comment' AND r.type='comment' AND n.revision=1 AND r.revision=1
     AND n.deleted_at IS NULL AND r.deleted_at IS NULL AND n.created_at=n.updated_at AND r.created_at=r.updated_at
     AND n.created_at>boundary_time AND t.started_at>n.created_at AND r.created_at BETWEEN t.started_at AND t.completed_at
     AND CASE WHEN coverage THEN
       n.content=E'/note\n\nT001-COVERAGE/1\n'||manifest
       AND r.content=E'/note\n\nT001-COVERAGE-REVIEW/1 '||n.id||chr(10)||replace(manifest,'受托逐项','独立逐项')
     ELSE n.content=E'/note\n\nT001-BOUNDARY/1 '||header||chr(10)||manifest
     AND r.content=E'/note\n\nT001-BOUNDARY-REVIEW/1 '||header||' '||n.id||chr(10)||manifest END
     AND (SELECT count(*)=2 AND count(DISTINCT x.comment_id)=2
            AND bool_and(x.event IN ('baseline','INSERT') AND (NOT coverage OR x.event='INSERT') AND x.after_image IS NOT DISTINCT FROM
              jsonb_build_object('id',z.id,'workspace',z.workspace_id,'parent',z.parent_id,'revision',z.revision,
               'deleted',z.deleted_at,'source',z.source_task_id,'author',z.author_id,'kind',z.author_type,
               'type',z.type,'created',z.created_at,'updated',z.updated_at,
               'sha',encode(sha256(convert_to(z.content,'UTF8')),'hex'),'signals',NULL))
          FROM release_guard.journal x JOIN public.comment z ON z.id=x.comment_id
          WHERE x.scope=j.scope AND x.comment_id IN (n.id,r.id)));
END $$;
REVOKE ALL ON FUNCTION release_guard.t001_boundary(release_guard.journal) FROM PUBLIC;

-- Keep every raw signal. The existing reviewer-only exception is limited to
-- a descriptive coverage disclaimer, never an instruction, edit or owner stop.
CREATE OR REPLACE FUNCTION release_guard.signal_pending(j release_guard.journal)
RETURNS boolean LANGUAGE plpgsql STABLE SET search_path=pg_catalog SET jit=off AS $$
BEGIN
 IF j.scope IN ('native_01a29cd901f47700b24cf8abd0c80326','native_01a29cd903b87b9397c9bbb2728d3221')
    AND release_guard.t001_boundary(j) THEN RETURN false; END IF;
 -- Check a pinned event before scanning the historical reviewer-only chain.
 IF release_guard.spent_clarified(j) OR release_guard.scope_clarified(j) THEN RETURN false; END IF;
 RETURN NOT EXISTS (
   SELECT FROM release_guard.origin o
   JOIN public.comment event_note ON event_note.id=j.comment_id AND event_note.issue_id=o.issue_id
   JOIN release_guard.journal orig ON orig.scope=o.scope AND orig.event IN ('INSERT','baseline')
       AND orig.after_image->>'signals' IS NOT NULL
   JOIN public.comment c ON c.issue_id=o.issue_id AND c.id=orig.comment_id
   JOIN public.agent_task_queue src ON src.id=c.source_task_id
   JOIN public.agent a ON a.id=c.author_id AND a.workspace_id=c.workspace_id
   JOIN public.comment n ON n.issue_id=c.issue_id AND n.workspace_id=c.workspace_id
        AND n.author_type='agent' AND n.author_id=c.author_id
   JOIN public.agent_task_queue att ON att.id=n.source_task_id
   WHERE o.scope=j.scope AND o.config->>'auto_bound'='true' AND j.event IN ('INSERT','baseline')
     AND (j.event<>'baseline' OR (
       (j.after_image->>'author') IS NOT DISTINCT FROM event_note.author_id::text
       AND (j.after_image->>'source') IS NOT DISTINCT FROM event_note.source_task_id::text
       AND (j.after_image->>'kind') IS NOT DISTINCT FROM event_note.author_type::text
       AND (j.after_image->>'parent') IS NOT DISTINCT FROM event_note.parent_id::text
       AND (j.after_image->>'revision') IS NOT DISTINCT FROM event_note.revision::text
       AND (j.after_image->>'workspace') IS NOT DISTINCT FROM event_note.workspace_id::text
       AND (j.after_image->>'type') IS NOT DISTINCT FROM event_note.type::text
       AND (j.after_image->>'id') IS NOT DISTINCT FROM event_note.id::text
       AND (j.after_image->>'created')::timestamptz IS NOT DISTINCT FROM event_note.created_at
       AND (j.after_image->>'updated')::timestamptz IS NOT DISTINCT FROM event_note.updated_at
       AND (j.after_image->>'deleted')::timestamptz IS NOT DISTINCT FROM event_note.deleted_at))
     AND (orig.event<>'baseline' OR (
       (orig.after_image->>'author') IS NOT DISTINCT FROM c.author_id::text
       AND (orig.after_image->>'source') IS NOT DISTINCT FROM c.source_task_id::text
       AND (orig.after_image->>'kind') IS NOT DISTINCT FROM c.author_type::text
       AND (orig.after_image->>'parent') IS NOT DISTINCT FROM c.parent_id::text
       AND (orig.after_image->>'revision') IS NOT DISTINCT FROM c.revision::text
       AND (orig.after_image->>'workspace') IS NOT DISTINCT FROM c.workspace_id::text
       AND (orig.after_image->>'type') IS NOT DISTINCT FROM c.type::text
       AND (orig.after_image->>'id') IS NOT DISTINCT FROM c.id::text
       AND (orig.after_image->>'created')::timestamptz IS NOT DISTINCT FROM c.created_at
       AND (orig.after_image->>'updated')::timestamptz IS NOT DISTINCT FROM c.updated_at
       AND (orig.after_image->>'deleted')::timestamptz IS NOT DISTINCT FROM c.deleted_at))
     AND j.after_image->'signals'='["all"]'::jsonb AND NOT (j.after_image ? 'stop_kind')
     AND c.workspace_id::text=o.config->>'workspace' AND a.archived_at IS NULL
     AND c.author_type='agent' AND c.author_id::text=o.config->>'reviewer'
     AND c.author_id::text<>o.config->>'agent' AND c.author_id::text<>o.config->>'approver'
     AND c.type='comment' AND c.revision=1 AND c.deleted_at IS NULL
     AND c.source_task_id::text=orig.after_image->>'source' AND c.author_id::text=orig.after_image->>'author'
     AND event_note.workspace_id=c.workspace_id AND event_note.type='comment'
     AND event_note.revision=1 AND event_note.deleted_at IS NULL
     AND encode(sha256(convert_to(event_note.content,'UTF8')),'hex')=j.after_image->>'sha'
     -- A quotation must point back to the same clarified source and contain no separate instruction.
     AND (event_note.id=c.id OR (
       event_note.author_type='agent' AND event_note.author_id=c.author_id
       AND event_note.source_task_id=n.source_task_id AND event_note.created_at>n.created_at
       AND event_note.created_at<=att.completed_at AND event_note.parent_id IS NOT DISTINCT FROM n.parent_id
       AND strpos(event_note.content,n.id::text)>0 AND strpos(event_note.content,c.id::text)>0
       AND event_note.content ~ 'Guard[[:space:]]+撤销(状态|历史|记录)未(覆盖|核实|验证)'
       AND event_note.content !~* 'AUTHZ-|拒绝|不同意|暂停|停止|终止|撤回|收回|暂缓|取消|作废|不要执行|先别执行'
       AND regexp_replace(event_note.content,
           'Guard[[:space:]]+撤销(状态|历史|记录)未(覆盖|核实|验证)|并非(表达|转达|表达或转达)撤销授权的意见|不推定实时撤销状态',
           '', 'g') !~ '撤销'
     ) OR (
       event_note.author_type='member' AND event_note.author_id::text=o.config->>'approver'
       AND event_note.created_at>c.created_at AND event_note.created_at<n.created_at
       AND event_note.parent_id IS DISTINCT FROM (o.config->>'question')::uuid
       AND event_note.parent_id IS DISTINCT FROM (o.config->>'authorization_source')::uuid
       AND strpos(event_note.content,'AUTHZ-STATUS-ONLY/1 '||c.id||' '||(orig.after_image->>'sha'))>0
       AND strpos(c.content,substring(event_note.content FROM '「(Guard[[:space:]]+撤销[^「」。；，,！]{1,24})」'))>0
       AND regexp_replace(event_note.content,'「Guard[[:space:]]+撤销(状态|历史|记录)(不在(本|该)(次)?(核查|结论|查询|验证)?(范围)?内|未核实|未验证|未知)」','')
         !~* '撤销|AUTHZ-(STOP|PAUSE|REVOKE)|拒绝|不同意|暂停|终止|撤回|收回|暂缓|取消|作废|不要执行|先别执行'
       AND regexp_replace(event_note.content,'(当作|视为|标记为|识别为|判为|真实|明确)停止(信号|意图)','','g') !~ '停止'
     ))
     AND encode(sha256(convert_to(c.content,'UTF8')),'hex')=orig.after_image->>'sha'
     AND src.issue_id=c.issue_id AND src.agent_id=c.author_id AND src.status='completed'
     AND c.created_at BETWEEN src.started_at AND src.completed_at
     AND n.type='comment' AND n.revision=1 AND n.deleted_at IS NULL
     AND n.content=concat('/note',chr(10),chr(10),'AUTHZ-STATUS-ONLY/1 ',c.id,' ',orig.after_image->>'sha')
     AND att.agent_id=c.author_id AND att.issue_id=c.issue_id AND att.status='completed'
     AND att.started_at>src.completed_at AND n.created_at BETWEEN att.started_at AND att.completed_at
     AND c.content !~* 'AUTHZ-|拒绝|不同意|暂停|停止|终止|撤回|收回|暂缓|取消|作废|不要执行|先别执行'
     AND c.content ~ 'Guard[[:space:]]+撤销(状态|历史|记录)'
     AND regexp_replace(regexp_replace(c.content,
        '(^|[。；，,！[:space:]]|及)Guard[[:space:]]+撤销(状态|历史|记录)(不在(本|该)(次)?(核查|结论|查询|验证)?(范围)?内|未核实|未验证|未知)([。；，,！[:space:]]|$)', '', 'g'),
        '未见(针对)?(本次|该)(请求|授权)的撤销[。；，,！[:space:]]|实时撤销(状态)?(均)?未(独立)?核实', '', 'g') !~ '撤销'
 ) AND CASE WHEN j.event='baseline' AND j.after_image->>'kind'='member'
            THEN NOT release_guard.notice_clarified(j) ELSE true END;
END
$$;
REVOKE ALL ON FUNCTION release_guard.signal_pending(release_guard.journal) FROM PUBLIC;
CREATE FUNCTION release_guard.trigger_identity() RETURNS text LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT string_agg(format('%s:%s:%s',tgname,oid,xmin),',' ORDER BY tgname)
 FROM pg_trigger WHERE tgrelid='public.comment'::regclass AND tgname IN
 ('release_guard_add','release_guard_edit','release_guard_drop','release_guard_reset')
$$;
-- A table reset invalidates the baseline. Normal writes remain card-scoped.
CREATE FUNCTION release_guard.invalidate() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog AS $$
BEGIN UPDATE release_guard.origin SET intact=false; RETURN NULL; END $$;
CREATE FUNCTION release_guard.snapshot(token_digest text, task uuid, binding text, ids uuid[])
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog SET timezone='UTC' AS $$
DECLARE
 target uuid; ws uuid; proj uuid; holder uuid; cfg jsonb; actor jsonb;
BEGIN
 IF pg_is_in_recovery() THEN RETURN NULL; END IF;
 SELECT config,issue_id INTO STRICT cfg,target FROM release_guard.origin WHERE scope=binding;
 ws := (cfg->>'workspace')::uuid;
 proj := (cfg->>'project')::uuid;
 holder := (cfg->>'agent')::uuid;
 SELECT jsonb_build_object('user',t.user_id,'agent',t.agent_id,'task',task,'workspace',ws,
    'issue',target,'project',proj,'revision',i.revision,'visibility',p.visibility,'started_at',q.started_at)
 INTO STRICT actor FROM public.task_token t JOIN public.agent_task_queue q ON q.id=t.task_id
 JOIN public.issue i ON i.id=q.issue_id JOIN public.project p ON p.id=i.project_id
 JOIN public.agent a ON a.id=q.agent_id AND a.workspace_id=ws AND a.archived_at IS NULL
 JOIN public.member m ON m.user_id=t.user_id AND m.workspace_id=ws
 WHERE t.token_hash=token_digest AND t.task_id=task AND t.workspace_id=ws AND t.agent_id=holder
   AND t.expires_at>clock_timestamp() AND q.agent_id=holder AND q.status='running'
   AND q.started_at<=clock_timestamp() AND q.completed_at IS NULL AND i.id=target AND i.workspace_id=ws
   AND i.assignee_id=holder AND i.assignee_type='agent' AND i.status='in_progress'
   AND p.id=proj AND p.workspace_id=ws AND (cfg->>'require_lead'='false' OR (p.lead_id=holder AND p.lead_type='agent'))
   AND p.visibility='workspace' AND p.archived_at IS NULL;
 IF cfg->>'auto_bound'='true' THEN
   actor:=actor || jsonb_build_object('membership_generation',release_guard.native_generation(cfg));
   IF actor->>'membership_generation' IS NULL THEN RETURN NULL; END IF;
 END IF;
 RETURN (
 WITH notes AS (
  SELECT c.id,c.issue_id,c.author_id,c.author_type,c.source_task_id,c.revision,c.created_at,
    c.updated_at,c.content,c.deleted_at,
    jsonb_build_object('id',q.id,'issue_id',q.issue_id,'workspace_id',ws,'agent_id',q.agent_id,
      'status',q.status,'started_at',q.started_at,'completed_at',q.completed_at) AS run
  FROM public.comment c JOIN public.agent_task_queue q ON q.id=c.source_task_id AND q.issue_id=target
  WHERE c.issue_id=target AND c.workspace_id=ws AND c.id=ANY(ids) AND c.type='comment'
 )
 SELECT jsonb_build_object(
   'remaining',(cfg->>'max_uses')::integer-(SELECT count(*) FROM release_guard.ticket WHERE scope=binding AND decision_id=cfg->>'decision_id' AND used_at IS NOT NULL),
   'proof',release_guard.proof(binding),
   -- A verified independent source is not itself a ticket or a recorded clearance.
   'verified_source',(SELECT c.id FROM public.comment c
      JOIN public.agent_task_queue q ON q.id=c.source_task_id AND q.agent_id=c.author_id
      JOIN public.agent a ON a.id=c.author_id AND a.workspace_id=ws AND a.archived_at IS NULL
      WHERE c.id=(cfg#>>'{registration_proof,verification}')::uuid
        AND c.issue_id=target AND c.workspace_id=ws AND c.author_type='agent' AND c.type='comment'
        AND c.author_id<>holder AND c.author_id::text<>coalesce(cfg->>'reviewer','')
        AND NOT EXISTS (SELECT FROM public.comment evidence
            WHERE evidence.id=ANY(ids) AND evidence.author_id=c.author_id)
        AND c.revision=1 AND c.deleted_at IS NULL AND q.issue_id=target AND q.status='completed'
        AND q.started_at<=c.created_at AND c.created_at<=c.updated_at AND c.updated_at<=q.completed_at
        AND q.completed_at<=(actor->>'started_at')::timestamptz
        AND cfg->'anchors'->(c.id::text)=jsonb_build_array('agent',c.author_id,
           encode(sha256(convert_to(c.content,'UTF8')),'hex'))),
   'actor',actor, 'origin',(SELECT to_jsonb(o) FROM release_guard.origin o WHERE scope=binding),
   'asset',(SELECT encode(sha256(convert_to(jsonb_build_array(id,comment_id,url,size_bytes)::text,'UTF8')),'hex')
      FROM public.attachment WHERE issue_id=target AND workspace_id=ws AND id=(cfg->>'asset')::uuid),
   'intact',NOT EXISTS(SELECT FROM release_guard.fault WHERE issue_id=target)
     AND (SELECT NOT suspended AND boot=pg_postmaster_start_time() AND trigger_identity=release_guard.trigger_identity() FROM release_guard.origin WHERE scope=binding) AND (SELECT count(*)=4 FROM pg_trigger WHERE tgrelid='public.comment'::regclass
     AND tgenabled='A' AND ((tgfoid='release_guard.capture()'::regprocedure AND tgname IN ('release_guard_add','release_guard_edit','release_guard_drop'))
        OR (tgfoid='release_guard.invalidate()'::regprocedure AND tgname='release_guard_reset'))),
   'anchors',coalesce((SELECT jsonb_agg(jsonb_build_array(id,author_type,author_id,revision,deleted_at,
               encode(sha256(convert_to(content,'UTF8')),'hex')) ORDER BY id)
      FROM public.comment WHERE issue_id=target AND workspace_id=ws AND id IN (SELECT jsonb_object_keys(cfg->'anchors')::uuid)),'[]'::jsonb),
   'signals',coalesce((SELECT jsonb_agg(jsonb_build_array(seq,comment_id,after_image->'signals') ORDER BY seq)
                  FROM release_guard.journal j WHERE j.scope=binding AND j.after_image->>'signals' IS NOT NULL AND release_guard.signal_pending(j)),'[]'::jsonb),
   'quality_sources',CASE WHEN cardinality(ids)>0 AND cfg ? 'quality_sources' THEN
     (SELECT coalesce(jsonb_agg(to_jsonb(src) ORDER BY src.id),'[]'::jsonb) FROM (
        SELECT c.id,c.issue_id,c.author_id,c.author_type,c.source_task_id,c.revision,c.created_at,
          c.updated_at,c.content,c.deleted_at
        FROM public.comment c WHERE c.issue_id=target AND c.workspace_id=ws AND c.type='comment'
          AND c.id=ANY(ARRAY(SELECT jsonb_array_elements_text(cfg->'quality_sources')::uuid))
      ) src) ELSE '[]'::jsonb END,
   'notes',coalesce((SELECT jsonb_agg(to_jsonb(n) ORDER BY id) FROM notes n),'[]'::jsonb)
 ));
EXCEPTION WHEN no_data_found OR too_many_rows THEN RETURN NULL;
END $$;
-- Re-read after acquiring the same row lock used by change capture. No lock across HTTP.
CREATE FUNCTION release_guard.receipt(token_digest text, task uuid, binding text, execution_id uuid)
RETURNS jsonb LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE s jsonb;
BEGIN
 s:=release_guard.snapshot(token_digest,task,binding,'{}');
 IF s IS NULL THEN RETURN NULL; END IF;
 -- NULL is reserved for a failed identity/scope check. Absence is scoped and point-in-time.
 IF NOT EXISTS(SELECT FROM release_guard.ticket WHERE scope=binding AND execution=execution_id) THEN
   RETURN jsonb_build_object('scope',binding,'execution',execution_id,'decision',s#>>'{origin,config,decision_id}',
      'action',s#>>'{origin,config,action}','remaining',s->'remaining','status',
      CASE WHEN s->>'intact'='true' AND s#>>'{origin,intact}'='true' AND NOT EXISTS(SELECT FROM release_guard.execution
           WHERE scope=binding AND execution=execution_id) THEN 'not_registered' ELSE 'unknown' END);
 END IF;
 RETURN (SELECT jsonb_build_object('execution',execution,'scope',scope,'task',task_id,
    'decision',decision_id,'version',version,'refs',refs,'issued',issued_at,'used',used_at,
    'action',s#>>'{origin,config,action}','remaining',s->'remaining',
    'status',CASE WHEN used_at IS NOT NULL AND EXISTS (SELECT FROM release_guard.execution e
           WHERE e.execution=execution_id AND e.scope=binding) THEN
        CASE WHEN s#>>'{origin,config,adapter}' <> 'external_effect' THEN 'registered'
          WHEN EXISTS(SELECT FROM release_guard.writer_report w WHERE w.execution=execution_id)
          THEN 'writer_returned' ELSE 'unknown' END
       WHEN used_at IS NOT NULL THEN 'unknown'
       WHEN s->>'intact' IS DISTINCT FROM 'true' OR epoch::text IS DISTINCT FROM s#>>'{origin,epoch}' THEN 'retired'
       WHEN expires_at<=clock_timestamp() THEN 'expired' ELSE 'unconsumed' END)
    FROM release_guard.ticket WHERE scope=binding AND execution=execution_id);
END $$;

CREATE FUNCTION release_guard.bind(token_digest text, task uuid, binding text, ids uuid[], stamp text,
   execution_id uuid, version_sha text, expected uuid)
RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path=pg_catalog SET timezone='UTC'
 SET lock_timeout='500ms' AS $$
DECLARE fresh jsonb; cfg jsonb; secret uuid; available int; decision text; generation uuid;
BEGIN
 IF current_setting('transaction_isolation') <> 'read committed' OR coalesce(cardinality(ids),0)=0
    OR stamp IS NULL OR version_sha IS NULL OR execution_id IS NULL THEN RETURN NULL; END IF;
 SELECT config,epoch INTO STRICT cfg,generation FROM release_guard.origin WHERE scope=binding FOR UPDATE NOWAIT;
 IF cfg->'purpose_unverified' IS NOT NULL AND cfg->'purpose_unverified'<>'false'::jsonb
   THEN RETURN NULL; END IF;
 decision:=cfg->>'decision_id';
 IF cfg ? 'delegation_id' THEN
   -- Keep the relation stable until the same transaction issues or consumes the ticket.
   LOCK TABLE release_guard.ticket IN ROW EXCLUSIVE MODE NOWAIT;
   IF NOT EXISTS (SELECT FROM pg_trigger WHERE tgrelid='release_guard.ticket'::regclass
      AND tgname='guard_delegated_ticket' AND tgenabled IN ('O','A') AND tgtype=23
      AND tgqual IS NULL AND tgfoid=to_regprocedure('release_guard.guard_delegated_ticket()')
      AND tgattr::text='') THEN RETURN NULL; END IF;
 END IF;
 IF cfg->>'adapter'='external_effect' AND NOT coalesce((cfg->'executions') ? execution_id::text,false)
   THEN RETURN NULL; END IF;
 IF cfg->>'auto_bound'='true' THEN
   PERFORM FROM public.member m JOIN public.agent r ON r.workspace_id=m.workspace_id
    WHERE m.workspace_id=(cfg->>'workspace')::uuid AND r.id=(cfg->>'reviewer')::uuid
      AND m.user_id=(cfg->>'approver')::uuid FOR SHARE OF m,r NOWAIT;
   IF NOT FOUND THEN RETURN NULL; END IF;
 END IF;
 IF cfg ? 'formal' THEN
   PERFORM FROM guard_evidence.grant_record WHERE logical_id=decision FOR SHARE NOWAIT;
   IF NOT FOUND THEN RETURN NULL; END IF;
 END IF;
 -- Serialize an operations correction against this exact proof. A conflicting writer wins.
 IF (cfg->'references') ? 'clearance' THEN
   -- Changes to the attestor, their completed Run or the evidence serialize with consumption.
   PERFORM FROM public.comment c JOIN public.agent_task_queue q ON q.id=c.source_task_id
     JOIN public.agent a ON a.id=c.author_id
     WHERE c.id=(cfg#>>'{registration_proof,verification}')::uuid
     FOR SHARE OF q,a NOWAIT;
   IF NOT FOUND THEN RETURN NULL; END IF;
   IF expected IS NOT NULL THEN
   PERFORM FROM release_guard.attestation t JOIN release_guard.origin o USING(scope,epoch,challenge,changes)
     WHERE t.scope=binding AND t.refs=ids
       AND t.evidence_id=(cfg#>>'{registration_proof,verification}')::uuid FOR SHARE OF t NOWAIT;
   IF NOT FOUND THEN RETURN NULL; END IF;
   END IF;
   PERFORM FROM public.comment c JOIN release_guard.origin o ON o.issue_id=c.issue_id
     WHERE o.scope=binding AND c.id=ids[array_position(ARRAY(SELECT jsonb_array_elements_text(cfg->'references')), 'clearance')]
       AND c.source_task_id=task AND c.author_type='agent' AND c.author_id=(cfg->>'agent')::uuid
       AND c.deleted_at IS NULL AND c.revision=1 AND c.type='comment'
       AND c.content=('/note'||chr(10)||chr(10)||'AUTHZ-NO-OBJECTION/1 '||binding||' '||o.challenge::text);
   IF NOT FOUND THEN RETURN NULL; END IF;
 END IF;
 -- Lock native identity and evidence rows, then recompute against the latest committed state.
 PERFORM FROM public.task_token t JOIN public.agent_task_queue q ON q.id=t.task_id
 JOIN public.agent a ON a.id=q.agent_id JOIN public.issue i ON i.id=q.issue_id
 JOIN public.project p ON p.id=i.project_id JOIN public.member m ON m.user_id=t.user_id AND m.workspace_id=t.workspace_id
 WHERE t.task_id=task AND t.token_hash=token_digest FOR SHARE OF t,q,a,i,p,m NOWAIT;
 IF NOT FOUND THEN RETURN NULL; END IF;
 PERFORM FROM public.attachment WHERE id=(cfg->>'asset')::uuid FOR SHARE NOWAIT;
 PERFORM FROM public.agent_task_queue WHERE id IN
  (SELECT source_task_id FROM public.comment WHERE id=ANY(ids)) FOR SHARE NOWAIT;
 fresh := release_guard.snapshot(token_digest,task,binding,ids);
 IF fresh IS NULL OR stamp IS DISTINCT FROM encode(sha256(convert_to((fresh-'remaining')::text,'UTF8')),'hex')
    OR fresh->>'intact' IS DISTINCT FROM 'true' OR fresh#>>'{origin,intact}' IS DISTINCT FROM 'true'
    OR fresh#>>'{proof,valid}' IS DISTINCT FROM 'true'
    OR ((cfg->'references') ? 'clearance' AND fresh->>'verified_source' IS NULL)
    OR cfg->>'level' IS NULL OR cfg->>'level' NOT IN ('2','3') OR cfg->>'independent' IS DISTINCT FROM 'true'
    OR (cfg->>'valid_from')::timestamptz>clock_timestamp()
    OR (cfg->>'valid_until')::timestamptz<=clock_timestamp()
    THEN RETURN NULL; END IF;
 SELECT (cfg->>'max_uses')::int-count(*) INTO available FROM release_guard.ticket
   WHERE scope=binding AND decision_id=decision AND used_at IS NOT NULL;
 IF available IS NULL OR available<=0 THEN RETURN NULL; END IF;
 IF cfg->>'auto_bound'='true' THEN
   IF cardinality(ids)<>1 OR jsonb_array_length(fresh->'notes')<>1
      OR NOT EXISTS(SELECT FROM jsonb_array_elements(fresh->'notes') n
         WHERE n->>'id'=ids[1]::text AND n->>'author_type'='agent' AND n->>'author_id'=cfg->>'reviewer'
            AND n->>'revision'='1' AND n->>'deleted_at' IS NULL AND n->>'source_task_id'=n#>>'{run,id}'
            AND n#>>'{run,status}'='completed' AND n#>>'{run,agent_id}'=cfg->>'reviewer'
            AND (n#>>'{run,started_at}')::timestamptz<=(n->>'created_at')::timestamptz
            AND (n->>'updated_at')::timestamptz<=(n#>>'{run,completed_at}')::timestamptz
            AND (n#>>'{run,completed_at}')::timestamptz<=clock_timestamp()
            AND (n->>'created_at')::timestamptz >= (cfg->>'approved_at')::timestamptz
            AND n->>'content'='/note'||chr(10)||chr(10)||'QUALIFICATION-REVIEW/1 '||(cfg->>'review_digest'))
      OR EXISTS(SELECT FROM jsonb_array_elements(fresh->'signals') ev, jsonb_array_elements_text(ev->2) sig(value)
         WHERE sig.value !~ '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
           OR (cfg->'anchors') ? sig.value OR sig.value=ANY(ids::text[]))
    THEN RETURN NULL; END IF;
 END IF;
 IF (cfg->'references') ? 'clearance' THEN
   -- Recheck the enrolled sources under the origin lock. Domain verdicts remain in the adapter.
   IF cardinality(ids)<>jsonb_array_length(cfg->'references')
      OR EXISTS (SELECT FROM jsonb_each(cfg->'anchors') a WHERE NOT EXISTS (
         SELECT FROM public.comment c WHERE c.id=a.key::uuid AND c.issue_id=(cfg->>'issue')::uuid
           AND c.workspace_id=(cfg->>'workspace')::uuid AND c.revision=1 AND c.deleted_at IS NULL
           AND a.value=jsonb_build_array(c.author_type,c.author_id,encode(sha256(convert_to(c.content,'UTF8')),'hex'))))
      OR EXISTS (SELECT FROM jsonb_array_elements(fresh->'signals') ev,
                  jsonb_array_elements_text(ev->2) sig(value)
                 WHERE sig.value='all' OR (cfg->'anchors') ? sig.value OR (cfg->'quality_sources') ? sig.value
                       OR sig.value=ANY(ids::text[]))
      OR EXISTS (SELECT FROM jsonb_each(cfg->'registration_proof') ref
                 WHERE jsonb_typeof(ref.value)='object' AND NOT EXISTS (
                    SELECT FROM jsonb_array_elements(fresh->'notes') n
                    WHERE n->>'id'=ref.value->>'comment_id' AND n->'revision'=ref.value->'revision'
                      AND n->>'source_task_id'=ref.value->>'run_id' AND n#>>'{run,status}'='completed'
                      AND n->>'deleted_at' IS NULL
                      AND encode(sha256(convert_to(n->>'content','UTF8')),'hex')=ref.value->>'content_sha256'))
     THEN RETURN NULL; END IF;
 END IF;
 IF expected IS NULL THEN
   IF (SELECT count(*) FROM release_guard.ticket WHERE scope=binding AND decision_id=decision
              AND epoch=generation AND used_at IS NULL AND expires_at>clock_timestamp()) >= available
     THEN RETURN NULL; END IF;
   secret:=gen_random_uuid();
   INSERT INTO release_guard.ticket(execution,secret_sha,task_id,scope,snapshot_sha,decision_id,
       refs,version,epoch,expires_at)
     VALUES (execution_id,sha256(convert_to(secret::text,'UTF8')),task,binding,stamp,decision,
           ids,version_sha,generation,clock_timestamp()+make_interval(secs=>(cfg->>'ttl')::int))
     ON CONFLICT (execution) DO UPDATE SET
       previous=release_guard.ticket.previous || jsonb_build_object('task',release_guard.ticket.task_id,
       'version',release_guard.ticket.version,'expired',release_guard.ticket.expires_at,'refs',release_guard.ticket.refs,'epoch',release_guard.ticket.epoch),
       refs=excluded.refs,epoch=excluded.epoch,
       secret_sha=excluded.secret_sha,task_id=excluded.task_id,snapshot_sha=excluded.snapshot_sha,
       version=excluded.version,issued_at=excluded.issued_at,expires_at=excluded.expires_at
     WHERE release_guard.ticket.scope=excluded.scope AND release_guard.ticket.decision_id=excluded.decision_id
       AND ((cfg->>'auto_bound'='true' AND release_guard.ticket.epoch<>excluded.epoch)
          OR (release_guard.ticket.epoch=excluded.epoch
       AND (release_guard.ticket.refs=excluded.refs OR (
            (cfg->'references') ? 'clearance' AND cardinality(release_guard.ticket.refs)=cardinality(ids)
            AND NOT EXISTS (SELECT FROM generate_subscripts(ids,1) AS r(i)
              WHERE cfg->'references'->>(i-1) <> 'clearance'
                AND release_guard.ticket.refs[i] IS DISTINCT FROM ids[i])))))
       AND release_guard.ticket.used_at IS NULL AND release_guard.ticket.expires_at<=clock_timestamp();
   IF NOT FOUND THEN RETURN NULL; END IF;
   IF (cfg->'references') ? 'clearance' THEN
     INSERT INTO release_guard.attestation(scope,epoch,challenge,changes,refs,evidence_id)
       VALUES(binding,generation,(fresh#>>'{origin,challenge}')::uuid,(fresh#>>'{origin,changes}')::bigint,
              ids,(fresh->>'verified_source')::uuid)
       ON CONFLICT DO NOTHING;
     PERFORM FROM release_guard.attestation t JOIN release_guard.origin o USING(scope,epoch,challenge,changes)
       WHERE t.scope=binding AND t.refs=ids AND t.evidence_id=(fresh->>'verified_source')::uuid FOR SHARE OF t NOWAIT;
     IF NOT FOUND THEN RAISE EXCEPTION 'conflicting verification'; END IF;
   END IF;
 ELSE
   UPDATE release_guard.ticket SET used_at=clock_timestamp() WHERE scope=binding AND execution=execution_id
     AND task_id=task AND secret_sha=sha256(convert_to(expected::text,'UTF8'))
     AND epoch=generation AND snapshot_sha=stamp AND version=version_sha AND refs=ids
     AND decision_id=decision AND used_at IS NULL AND issued_at<=clock_timestamp()
     AND expires_at>clock_timestamp();
   IF NOT FOUND THEN RETURN NULL; END IF;
   INSERT INTO release_guard.execution(execution,scope,decision_id,action,purpose,candidate,actor,evidence,version,committed_at)
   VALUES (execution_id,binding,decision,cfg->>'action',cfg->>'purpose',cfg->>'candidate',fresh->'actor',
    jsonb_build_object('references',ids,'policy',cfg->>'policy','epoch',generation,'snapshot',stamp,
       'proof',fresh->'proof','attestation',fresh->'verified_source','changes',fresh#>'{origin,changes}','anchors',fresh->'anchors','asset',fresh->'asset',
       'notes',(SELECT jsonb_agg(jsonb_build_array(n->'id',n->'revision',n->'source_task_id',
         encode(sha256(convert_to(n->>'content','UTF8')),'hex')) ORDER BY n->>'id')
        FROM jsonb_array_elements(fresh->'notes') n)),version_sha,clock_timestamp());
   available:=available-1;
 END IF;
 RETURN jsonb_build_object('secret',secret,'remaining',available,'execution',execution_id);
END $$;
GRANT USAGE ON SCHEMA release_guard TO release_guard_reader;
GRANT EXECUTE ON FUNCTION release_guard.bind(text,uuid,text,uuid[],text,uuid,text,uuid) TO release_guard_reader;
GRANT EXECUTE ON FUNCTION release_guard.snapshot(text,uuid,text,uuid[]) TO release_guard_reader;
GRANT EXECUTE ON FUNCTION release_guard.receipt(text,uuid,text,uuid) TO release_guard_reader;
RESET ROLE;
-- Same transaction as trigger installation, no bootstrap/activation gap.
LOCK TABLE public.comment IN SHARE ROW EXCLUSIVE MODE;
-- Only the installer supplies bindings. Compile a single native WHEN filter per event.
CREATE TEMP TABLE enrollment ON COMMIT DROP AS
 SELECT value AS cfg,(value->>'issue')::uuid AS issue_id FROM jsonb_array_elements(:'bindings'::jsonb);
DO $block$
DECLARE ids text;
BEGIN
 SELECT string_agg(DISTINCT quote_literal(issue_id::text)||'::uuid',',') INTO STRICT ids FROM enrollment;
 IF ids IS NULL OR EXISTS(SELECT FROM enrollment e LEFT JOIN public.issue i ON i.id=e.issue_id
   WHERE i.id IS NULL OR i.workspace_id IS DISTINCT FROM (cfg->>'workspace')::uuid
    OR i.project_id IS DISTINCT FROM (cfg->>'project')::uuid)
 THEN RAISE EXCEPTION 'missing or mismatched deployment scope'; END IF;
 EXECUTE format('CREATE TRIGGER release_guard_add AFTER INSERT ON public.comment FOR EACH ROW WHEN (NEW.issue_id IN (%s)) EXECUTE FUNCTION release_guard.capture()',ids);
 EXECUTE format('CREATE TRIGGER release_guard_edit AFTER UPDATE ON public.comment FOR EACH ROW WHEN (NEW.issue_id IN (%1$s) OR OLD.issue_id IN (%1$s)) EXECUTE FUNCTION release_guard.capture()',ids);
 EXECUTE format('CREATE TRIGGER release_guard_drop AFTER DELETE ON public.comment FOR EACH ROW WHEN (OLD.issue_id IN (%s)) EXECUTE FUNCTION release_guard.capture()',ids);
END $block$;
CREATE TRIGGER release_guard_reset AFTER TRUNCATE ON public.comment FOR EACH STATEMENT EXECUTE FUNCTION release_guard.invalidate();
ALTER TABLE public.comment ENABLE ALWAYS TRIGGER release_guard_reset;
ALTER TABLE public.comment ENABLE ALWAYS TRIGGER release_guard_add;
ALTER TABLE public.comment ENABLE ALWAYS TRIGGER release_guard_edit;
ALTER TABLE public.comment ENABLE ALWAYS TRIGGER release_guard_drop;
INSERT INTO release_guard.journal(scope,comment_id,event,after_image)
 SELECT cfg->>'id',c.id,'baseline',release_guard.image(c,cfg)
 FROM enrollment e JOIN public.comment c ON c.issue_id=e.issue_id ORDER BY c.id;
INSERT INTO release_guard.origin(scope,config,issue_id,started,baseline_sha256,trigger_identity,roots,rows,intact)
 SELECT cfg->>'id',cfg,e.issue_id,clock_timestamp(),encode(sha256(convert_to(
 coalesce(jsonb_agg(after_image ORDER BY comment_id) FILTER(WHERE seq IS NOT NULL)::text,'[]'),'UTF8')),'hex'),
 release_guard.trigger_identity(),count(seq) FILTER(WHERE after_image->>'parent' IS NULL),count(seq),
 NOT EXISTS (SELECT FROM public.comment c WHERE c.issue_id=e.issue_id
   AND (c.workspace_id IS DISTINCT FROM (cfg->>'workspace')::uuid OR (c.parent_id IS NOT NULL AND NOT EXISTS
    (SELECT FROM public.comment r WHERE r.id=c.parent_id AND r.issue_id=c.issue_id))))
 FROM enrollment e LEFT JOIN release_guard.journal j ON j.scope=cfg->>'id' GROUP BY cfg,e.issue_id;
COMMIT;
