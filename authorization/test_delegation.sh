#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
id=$(docker run --network none --pull never --memory 400m --tmpfs /var/lib/postgresql/data -d -e POSTGRES_USER=multica -e POSTGRES_HOST_AUTH_METHOD=trust "${PG_IMAGE:?}")
trap 'docker rm -fv "$id" >/dev/null' EXIT
for i in {1..45}; do docker exec "$id" pg_isready -h 127.0.0.1 -U multica && break; sleep 1; done
docker exec "$id" createdb -U multica synthetic
bindings=$(python3 -IB test_effects.py bindings)
pg(){ docker exec -i "$id" psql -XqAt -v ON_ERROR_STOP=1 -U multica -d synthetic "$@"; }
(cat fixture.sql;python3 -IB test_effects.py seed;cat install.sql reference.sql evidence/schema.sql board_access.sql read_api.sql sources.sql effect.sql context.sql delegation.sql delegation_read.sql) |pg -v readers='[]' -v bindings="$bindings"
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
pg <delegation_fixture.sql
pg <<'SQL'
SET search_path=release_guard,public;
CREATE FUNCTION public.attempt(s text, n int) RETURNS void LANGUAGE SQL AS $$
 INSERT INTO release_guard.ticket(execution,secret_sha,task_id,scope,snapshot_sha,decision_id,refs,version,epoch,expires_at)
 SELECT (config->'executions'->>n)::uuid,'test',gen_random_uuid(),scope,'test',config->>'decision_id','{}','test',epoch,now()+interval '5 min'
 FROM release_guard.origin WHERE scope=s
$$;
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
