#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
id=$(docker run --network none --pull never --memory 400m --tmpfs /var/lib/postgresql/data -d -e POSTGRES_USER=multica -e POSTGRES_HOST_AUTH_METHOD=trust "${PG_IMAGE:?}")
trap 'docker rm -fv "$id" >/dev/null' EXIT
for i in {1..45}; do docker exec "$id" pg_isready -h 127.0.0.1 -U multica && break; sleep 1; done
docker exec "$id" createdb -U multica synthetic
bindings=$(python3 -IB test_effects.py bindings)
pg(){ docker exec -i "$id" psql -XqAt -v ON_ERROR_STOP=1 -U multica -d synthetic "$@"; }
(cat fixture.sql;python3 -IB test_effects.py seed;cat install.sql reference.sql evidence/schema.sql board_access.sql read_api.sql sources.sql effect.sql context.sql native_answer.sql native_sources.sql delegation.sql delegation_read.sql internal_signoff.sql) |pg -v readers='[]' -v bindings="$bindings"
python3 -IB test_effects.py evidence | pg
# Same frozen child under explicit ongoing project and workspace mandates.
for kind in project workspace;do
 { echo BEGIN';'
   sed -e "s/'issue',c.id/'$kind',c.id/" -e "s/false,2,false,'2020-01-01','2100-01-01',false/false,NULL,true,'2020-01-01',NULL,true/" \
    -e "s/i.project_id,c.issue_id/CASE WHEN '$kind'='workspace' THEN NULL ELSE i.project_id END,c.issue_id/" \
    -e "s/workspace,project,expires_at FROM delegation/workspace,(SELECT project_id FROM issue WHERE id=delegation.issue),'2100-01-01' FROM delegation/" \
    -e "s/principal,workspace,project,issue/principal,workspace,(SELECT project_id FROM issue WHERE id=d.issue),issue/" delegation_fixture.sql
   cat <<'SQL'
SELECT decide_delegation('cloud-dot',request_id,1,'approve','test') FROM delegation_request WHERE scope='test.cover.claim';
DO $$
BEGIN
 BEGIN
  UPDATE issue SET project_id=gen_random_uuid() WHERE id=(SELECT issue FROM delegation);
  PERFORM check_delegation('test.cover.claim'); ASSERT false;
 EXCEPTION WHEN no_data_found THEN NULL; END;
END $$;
ROLLBACK;
SQL
 } |pg
done
{ echo "INSERT INTO public.comment(id,workspace_id,issue_id,author_type,author_id,content)
 SELECT gen_random_uuid(),workspace_id,id,'member','e4bbeb4b-52ec-44bd-94c1-0795c376ed05','question' FROM public.issue WHERE id::text LIKE '1111%';"
 sed -e 's/issue_id,author_type/issue_id,parent_id,author_type/' -e "s/task_issue.issue_id,'member'/task_issue.issue_id,(SELECT id FROM comment WHERE content='question'),'member'/" delegation_fixture.sql
} |pg
pg <test_internal_signoff.sql
pg <<'SQL'
SET search_path=release_guard,public;
CREATE FUNCTION public.attempt(s text, n int) RETURNS void LANGUAGE SQL AS $$
 INSERT INTO release_guard.ticket(execution,secret_sha,task_id,scope,snapshot_sha,decision_id,refs,version,epoch,expires_at)
 SELECT (config->'executions'->>n)::uuid,'test',gen_random_uuid(),scope,'test',config->>'decision_id','{}','test',epoch,now()+interval '5 min'
 FROM release_guard.origin WHERE scope=s
$$;
-- Independent parent card under workspace capture, with a healthy decoy on
-- the same issue. No source creates an execution grant.
BEGIN;
SELECT guard_evidence.enable_native(workspace_id) FROM issue LIMIT 1;
DO $$
DECLARE d delegation; k text; s text:='test.episode.accept'; rid uuid:=gen_random_uuid();
 cfg jsonb; fingerprint text; phase int; failure text;
BEGIN
 SELECT * INTO STRICT d FROM delegation;
 d.id:=gen_random_uuid(); d.issue:=gen_random_uuid(); d.evidence:=gen_random_uuid();
 d.scope_kind:='project'; d.actions:=ARRAY['episode.accept']; d.by_action:=true; d.resource:=NULL;
 INSERT INTO issue SELECT d.issue,workspace_id,project_id,assignee_type,assignee_id,status,1 FROM issue
  WHERE id=(SELECT issue FROM delegation);
 INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content)
  VALUES(d.evidence,d.workspace,d.issue,'member',d.principal,'verified');
 INSERT INTO delegation SELECT d.*;
 SELECT w.fingerprint INTO STRICT fingerprint FROM guard_evidence.native_workspace w
  WHERE w.workspace_id=d.workspace AND d.issue<>ALL(w.excluded)
  AND w.fingerprint=release_guard.extra_identity(w.workspace_id);
 k:='mandate_source_'||replace(d.evidence::text,'-','');
 cfg:=jsonb_build_object('workspace',d.workspace,'evidence',d.evidence,'evidence_revision',d.evidence_revision,
   'evidence_sha',d.evidence_sha,'capture_fingerprint',fingerprint);
 INSERT INTO journal(scope,comment_id,event,after_image)
  SELECT k,id,'baseline',release_guard.image(n,cfg) FROM public.comment n WHERE id=d.evidence;
 INSERT INTO origin(scope,config,issue_id,started,baseline_sha256,trigger_identity,roots,rows)
  SELECT k,cfg,d.issue,clock_timestamp(),encode(sha256(convert_to(jsonb_agg(after_image)::text,'UTF8')),'hex'),
   trigger_identity(),1,1 FROM journal WHERE scope=k;
 INSERT INTO origin(scope,config,issue_id,started,baseline_sha256,trigger_identity,roots,rows)
  SELECT 'test.decoy',jsonb_build_object('workspace',d.workspace,'issue',d.issue,'decision_id','other'),issue_id,started,
   baseline_sha256,trigger_identity,roots,rows FROM origin WHERE scope=k;
 INSERT INTO journal(scope,comment_id,event,after_image)
  SELECT 'test.decoy',comment_id,event,after_image FROM journal WHERE scope=k;
 UPDATE origin SET config=config||jsonb_build_object('instance_id','tencent','delegation_id',d.id) WHERE scope=s;
 INSERT INTO delegation_request(request_id,parent,revision,scope,frozen)
  SELECT rid,d.id,1,s,config FROM origin WHERE scope=s;
 INSERT INTO viewer_acl SELECT s,channel,d.principal,d.workspace,d.project,(config->>'issue')::uuid
  FROM origin CROSS JOIN unnest(ARRAY['board','connector']) channel WHERE scope=s;
 ASSERT delegation_read(s,d.principal)->>'status'='active';
 FOR phase IN 1..3 LOOP
  FOREACH failure IN ARRAY ARRAY['add','edit','drop','reenabled','workspace_lost','fingerprint','evidence','evidence_revision','evidence_sha','missing','moved','journal','suspended'] LOOP
   BEGIN
    IF phase>=2 THEN PERFORM decide_delegation('cloud-dot',rid,1,'approve','test'); END IF;
    IF phase=3 THEN PERFORM attempt(s,0); END IF;
    CASE failure
     WHEN 'add','edit','drop' THEN
      EXECUTE format('ALTER TABLE public.comment DISABLE TRIGGER %I','guard_'||replace(d.workspace::text,'-','')||'_'||failure);
      ASSERT (check_delegation('test.cover.claim')).id IS NOT NULL;
     WHEN 'reenabled' THEN
      EXECUTE format('ALTER TABLE public.comment DISABLE TRIGGER %I','guard_'||replace(d.workspace::text,'-','')||'_edit');
      EXECUTE format('ALTER TABLE public.comment ENABLE ALWAYS TRIGGER %I','guard_'||replace(d.workspace::text,'-','')||'_edit');
     WHEN 'workspace_lost' THEN DELETE FROM guard_evidence.native_workspace WHERE workspace_id=d.workspace;
     WHEN 'fingerprint' THEN UPDATE origin SET config=config-'capture_fingerprint' WHERE scope=k;
     WHEN 'missing' THEN DELETE FROM origin WHERE scope=k;
     WHEN 'moved' THEN UPDATE origin SET issue_id=gen_random_uuid() WHERE scope=k;
     WHEN 'journal' THEN DELETE FROM journal WHERE scope=k;
     WHEN 'suspended' THEN UPDATE origin SET suspended=true WHERE scope=k;
     ELSE UPDATE origin SET config=config||jsonb_build_object(failure,'wrong') WHERE scope=k;
    END CASE;
    ASSERT delegation_read(s,d.principal)->>'status'='unverified',failure;
    ASSERT delegation_read(s,d.principal)->>'impact'='stop_and_reconcile',failure;
    ASSERT delegation_status(s,d.principal)->0->>'impact' LIKE '停止%',failure;
    BEGIN
     CASE phase
      WHEN 1 THEN PERFORM decide_delegation('cloud-dot',rid,1,'approve','test');
      WHEN 2 THEN PERFORM attempt(s,0);
      ELSE UPDATE ticket SET used_at=now() WHERE scope=s;
     END CASE;
     ASSERT false,failure;
    EXCEPTION WHEN no_data_found THEN NULL; END;
    ASSERT NOT EXISTS(SELECT FROM ticket WHERE used_at IS NOT NULL);
    RAISE EXCEPTION SQLSTATE 'P0004' USING MESSAGE='rollback case';
   EXCEPTION WHEN SQLSTATE 'P0004' THEN IF SQLERRM<>'rollback case' THEN RAISE; END IF;
   END;
  END LOOP;
 END LOOP;
 PERFORM decide_delegation('cloud-dot',rid,1,'approve','test');
 PERFORM attempt(s,0);
 UPDATE ticket SET used_at=now() WHERE scope=s;
 ASSERT (SELECT count(*)=1 FROM ticket WHERE used_at IS NOT NULL);
END $$;
ROLLBACK;
SELECT 'PASS dedicated parent, legacy coexistence, 39 capture denials';
-- Each negative starts with the same permitted guest and real ticket trigger.
BEGIN;
UPDATE member SET role='guest' WHERE user_id IN (SELECT subject FROM delegate_identity);
INSERT INTO project_member(workspace_id,project_id,user_id) SELECT workspace,project,subject FROM delegate_identity;
INSERT INTO viewer_acl SELECT scope,'connector',viewer,workspace_id,project_id,issue_id FROM viewer_acl;
DO $$
DECLARE s text:='test.recording.claim'; rid uuid; d delegation; phase int; failure text; root uuid; guest uuid; sibling uuid:=gen_random_uuid();
BEGIN
 SELECT * INTO STRICT d FROM delegation;
 SELECT subject INTO STRICT guest FROM delegate_identity;
 INSERT INTO viewer_acl SELECT scope,channel,guest,workspace_id,project_id,issue_id FROM viewer_acl;
 ASSERT delegation_read(s,guest)->>'status'='active';
 ASSERT jsonb_array_length(delegation_status(s,guest))=1;
 SELECT request_id INTO STRICT rid FROM delegation_request WHERE scope=s;
 INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content)
 VALUES(sibling,d.workspace,d.issue,'member',d.principal,'another question');
 SELECT parent_id INTO STRICT root FROM comment WHERE id=d.evidence;
 ASSERT root IS NOT NULL;
 INSERT INTO comment(id,workspace_id,issue_id,parent_id,author_type,author_id,content)
 VALUES(gen_random_uuid(),d.workspace,d.issue,sibling,'member',d.principal,'撤销本委托'),
       (gen_random_uuid(),d.workspace,d.issue,root,'member',d.principal,'收到');
 INSERT INTO comment(id,workspace_id,issue_id,parent_id,author_type,author_id,content)
 VALUES(gen_random_uuid(),d.workspace,d.issue,d.evidence,'member',d.principal,'不撤销本委托。');
 FOR phase IN 1..3 LOOP
  FOREACH failure IN ARRAY ARRAY['guest_removed','wrong_project','member_removed','principal_demoted','暂停本委托','撤销本委托','edited','deleted','root_pause','root_revoke','root_changed' ] LOOP
   BEGIN
    IF phase>=2 THEN PERFORM decide_delegation('cloud-dot',rid,1,'approve','test'); END IF;
    IF phase=3 THEN PERFORM attempt(s,0); END IF;
    CASE failure
     WHEN 'root_changed' THEN UPDATE comment SET revision=2 WHERE id=root;
     WHEN 'root_pause','root_revoke' THEN
      INSERT INTO comment(id,workspace_id,issue_id,parent_id,author_type,author_id,content)
      VALUES(gen_random_uuid(),d.workspace,d.issue,root,'member',d.principal,
             CASE WHEN failure='root_pause' THEN '暂停本委托' ELSE '撤销本委托' END);
     WHEN 'guest_removed' THEN DELETE FROM project_member;
     WHEN 'wrong_project' THEN UPDATE project_member SET project_id=gen_random_uuid();
     WHEN 'member_removed' THEN DELETE FROM member WHERE role='guest';
     WHEN 'principal_demoted' THEN UPDATE member SET role='member' WHERE user_id=d.principal;
     ELSE
      INSERT INTO comment(id,workspace_id,issue_id,parent_id,author_type,author_id,content)
       VALUES(gen_random_uuid(),d.workspace,d.issue,d.evidence,'member',d.principal,
        CASE WHEN failure IN ('edited','deleted') THEN '撤销本委托' ELSE failure END);
      IF failure='edited' THEN UPDATE comment SET revision=2,content='收到' WHERE parent_id=d.evidence AND content='撤销本委托'; END IF;
      IF failure='deleted' THEN DELETE FROM comment WHERE parent_id=d.evidence AND content='撤销本委托'; END IF;
    END CASE;
    IF failure IN ('guest_removed','wrong_project','member_removed') THEN
     ASSERT delegation_read(s,guest) IS NULL;
     ASSERT delegation_status(s,guest)='[]'::jsonb;
    END IF;
    ASSERT delegation_read(s,d.principal)->>'status'='unverified', failure;
    ASSERT delegation_status(s,d.principal)->0->>'impact' LIKE '停止%', failure;
    BEGIN
     CASE phase
      WHEN 1 THEN PERFORM decide_delegation('cloud-dot',rid,1,'approve','test');
      WHEN 2 THEN PERFORM attempt(s,0);
      ELSE UPDATE ticket SET used_at=now() WHERE scope=s;
     END CASE;
     ASSERT false, failure;
    EXCEPTION WHEN no_data_found THEN NULL; END;
    ASSERT NOT EXISTS(SELECT FROM ticket WHERE used_at IS NOT NULL);
    RAISE EXCEPTION SQLSTATE 'P0004' USING MESSAGE='rollback case';
   EXCEPTION WHEN SQLSTATE 'P0004' THEN IF SQLERRM<>'rollback case' THEN RAISE; END IF;
   END;
  END LOOP;
 END LOOP;
 PERFORM decide_delegation('cloud-dot',rid,1,'approve','test');
 PERFORM attempt(s,0);
 UPDATE ticket SET used_at=now() WHERE scope=s;
 ASSERT (SELECT count(*)=1 FROM ticket WHERE used_at IS NOT NULL);
END $$;
ROLLBACK;
SELECT 'PASS guest, mandate, readback and 33 stage denials';
DO $$
DECLARE rid uuid; v uuid; s text:='test.recording.claim';
BEGIN
 SELECT request_id INTO STRICT rid FROM delegation_request WHERE scope=s;
 SELECT principal INTO STRICT v FROM delegation;
 ASSERT delegation_status(s,gen_random_uuid())='[]'::jsonb;
 ASSERT delegation_read(s,v) IS NULL;
 INSERT INTO viewer_acl SELECT scope,'connector',viewer,workspace_id,project_id,issue_id FROM viewer_acl WHERE scope=s;
 ASSERT delegation_read(s,v)->>'decision'='pending';
 ASSERT NOT (delegation_read(s,v) ?| ARRAY['remaining','reason','evidence']);
 DELETE FROM viewer_acl WHERE channel='connector';
 ASSERT delegation_read(s,v) IS NULL;
 INSERT INTO viewer_acl SELECT scope,'connector',viewer,workspace_id,project_id,issue_id FROM viewer_acl WHERE scope=s;
 BEGIN PERFORM attempt(s,0); ASSERT false; EXCEPTION WHEN raise_exception THEN NULL; END;
 BEGIN PERFORM decide_delegation('other',rid,1,'approve','test'); ASSERT false; EXCEPTION WHEN raise_exception THEN NULL; END;
 BEGIN PERFORM decide_delegation('cloud-dot',request_id,1,'approve','test') FROM delegation_request WHERE scope='test.media.publish'; ASSERT false; EXCEPTION WHEN no_data_found THEN NULL; END;
 -- Exercise terminal alternatives in rolled-back subtransactions.
 FOR n IN 1..3 LOOP
  BEGIN
   PERFORM decide_delegation('cloud-dot',rid,1,(ARRAY['reject','return','escalate'])[n],'test');
   ASSERT (SELECT status FROM delegation_request WHERE request_id=rid)=(ARRAY['reject','return','escalate'])[n];
   RAISE EXCEPTION SQLSTATE 'P0004' USING MESSAGE='rollback alternative';
  EXCEPTION WHEN SQLSTATE 'P0004' THEN
   IF SQLERRM <> 'rollback alternative' THEN RAISE; END IF;
  END;
 END LOOP;
 PERFORM decide_delegation('cloud-dot',rid,1,'approve','test');
 PERFORM decide_delegation('cloud-dot',rid,1,'approve','test');
 BEGIN PERFORM decide_delegation('cloud-dot',rid,1,'reject','test'); ASSERT false; EXCEPTION WHEN raise_exception THEN NULL; END;
 PERFORM decide_delegation('cloud-dot',request_id,1,'approve','test') FROM delegation_request WHERE scope='test.cover.claim';
 PERFORM attempt(s,0);
 ASSERT delegation_status(s,v)->0->>'reserved'='1';
 UPDATE ticket SET used_at=clock_timestamp() WHERE scope=s;
 ASSERT delegation_status(s,v)->0->>'consumed'='1';
END $$;
SQL
pg -c "BEGIN;SELECT public.attempt('test.cover.claim',0);SELECT pg_sleep(2);COMMIT;" </dev/null &
job=$!
for i in {1..40}; do
 if [ "$(pg -c "SELECT count(*) FROM pg_stat_activity WHERE wait_event='PgSleep'" </dev/null)" = 1 ];then break;fi
 sleep .1
done
if err=$(pg -c "SELECT public.attempt('test.recording.claim',1)" </dev/null 2>&1);then exit 1;fi
[[ $err == *'could not obtain lock'* ]] || { echo "$err"; exit 1; }
wait "$job"
pg <<'SQL'
SET search_path=release_guard,public;
DO $$
BEGIN
 ASSERT (SELECT count(*) FROM ticket)=2;
 BEGIN PERFORM attempt('test.recording.claim',1); ASSERT false; EXCEPTION WHEN raise_exception THEN NULL; END;
 BEGIN
   UPDATE comment SET revision=revision+1 WHERE content='verified';
   UPDATE ticket SET used_at=now() WHERE used_at IS NULL;
   ASSERT false;
 EXCEPTION WHEN no_data_found THEN NULL; END;
 BEGIN
   UPDATE delegate_identity SET active=false;
   UPDATE ticket SET used_at=now() WHERE used_at IS NULL;
   ASSERT false;
 EXCEPTION WHEN no_data_found THEN NULL; END;
 UPDATE delegation SET revision=revision+1,status='paused';
 BEGIN UPDATE ticket SET used_at=now() WHERE used_at IS NULL; ASSERT false; EXCEPTION WHEN no_data_found THEN NULL; END;
 UPDATE delegation SET revision=revision+1,status='revoked';
 ASSERT (SELECT delegation_read(scope,viewer)->>'status' FROM viewer_acl WHERE channel='connector')='revoked';
 BEGIN UPDATE delegation SET revision=revision+1,status='active'; ASSERT false; EXCEPTION WHEN raise_exception THEN NULL; END;
END $$;
SQL
echo PASS
