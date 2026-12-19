BEGIN;
SET LOCAL search_path=release_guard,public;
DO $$
DECLARE d delegation; who text; sub uuid:=gen_random_uuid(); lead_id uuid; review_id uuid; card uuid;
 q uuid; v uuid; tq uuid; tv uuid; stamp timestamptz; candidate text:=repeat('a',64);
 prior uuid; response jsonb; k text; cfg jsonb; f text;
BEGIN
 ASSERT current_database()='synthetic';
 SELECT * INTO STRICT d FROM delegation;
 SELECT issue INTO card FROM delegation;
 SELECT p.lead_id INTO lead_id FROM project p WHERE p.id=d.project;
 review_id:=gen_random_uuid(); INSERT INTO agent VALUES(review_id,d.workspace,gen_random_uuid(),NULL);
 PERFORM guard_evidence.enable_native(d.workspace);
 who:='oauth:'||sub::text;
 d.issue:=gen_random_uuid(); d.evidence:=gen_random_uuid(); d.delegate:=who; d.id:=gen_random_uuid();
 d.scope_kind:='project'; d.actions:=ARRAY['delivery.signoff']; d.purpose:='internal_delivery';
 d.by_action:=true;d.resource:=NULL;d.unmetered:=true;d.use_limit:=NULL;d.until_revoked:=true;d.expires_at:=NULL;
 INSERT INTO issue SELECT d.issue,workspace_id,project_id,assignee_type,assignee_id,status,1 FROM issue WHERE id=card;
 INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content)
  VALUES(d.evidence,d.workspace,d.issue,'member',d.principal,'verified');
 SELECT fingerprint INTO STRICT f FROM guard_evidence.native_workspace WHERE workspace_id=d.workspace;
 k:='mandate_source_'||replace(d.evidence::text,'-','');
 cfg:=jsonb_build_object('workspace',d.workspace,'evidence',d.evidence,'evidence_revision',1,'evidence_sha',d.evidence_sha,'capture_fingerprint',f);
 INSERT INTO journal(scope,comment_id,event,after_image) SELECT k,id,'baseline',release_guard.image(n,cfg) FROM public.comment n WHERE id=d.evidence;
 INSERT INTO origin(scope,config,issue_id,started,baseline_sha256,trigger_identity,roots,rows)
  SELECT k,cfg,d.issue,clock_timestamp(),encode(sha256(convert_to(jsonb_agg(after_image)::text,'UTF8')),'hex'),trigger_identity(),1,1 FROM journal WHERE scope=k;
 d.valid_from:=clock_timestamp()-interval '1 hour';
 INSERT INTO delegation SELECT d.*;
 BEGIN
  INSERT INTO delegate_identity(actor,active,subject,workspace,project,g8_mandate)
   VALUES(who,true,sub,d.workspace,gen_random_uuid(),d.id);
  ASSERT false;
 EXCEPTION WHEN no_data_found THEN NULL; END;
 BEGIN
  INSERT INTO delegate_identity VALUES(who,true,sub,d.workspace,d.project,now()+interval '4 years',d.id);
  ASSERT false;
 EXCEPTION WHEN raise_exception THEN NULL; END;
 BEGIN
  INSERT INTO delegate_identity VALUES(who,true,sub,d.workspace,d.project,now()+interval '1 day',d.id);
  ASSERT (SELECT expires_at=now()+interval '1 day' FROM delegate_identity WHERE actor=who);
  RAISE SQLSTATE 'P0004' USING MESSAGE='short';
 EXCEPTION WHEN SQLSTATE 'P0004' THEN IF SQLERRM<>'short' THEN RAISE;END IF; END;
 BEGIN
  PERFORM register_g8_identity(d.id,clock_timestamp()+interval '200 milliseconds');
  PERFORM pg_sleep(.25);
  PERFORM internal_signoff(who,d.project,NULL,NULL,NULL,NULL);
  ASSERT false;
 EXCEPTION WHEN no_data_found THEN NULL; END;
 PERFORM register_g8_identity(d.id);
 BEGIN PERFORM register_g8_identity(d.id); ASSERT false; EXCEPTION WHEN unique_violation THEN NULL; END;
 ASSERT NOT has_function_privilege('release_guard_reader','release_guard.register_g8_identity(uuid,timestamptz)','EXECUTE');
 ASSERT (SELECT expires_at AT TIME ZONE 'Asia/Shanghai'=(d.valid_from AT TIME ZONE 'Asia/Shanghai')+interval '3 years'
   FROM delegate_identity WHERE actor=who);
 ASSERT internal_signoff(who,d.project,NULL,NULL,NULL,NULL)->'pending'='[]';
 BEGIN PERFORM internal_signoff(who,gen_random_uuid(),NULL,NULL,NULL,NULL);ASSERT false;EXCEPTION WHEN no_data_found THEN NULL;END;
 BEGIN PERFORM internal_signoff('oauth:'||gen_random_uuid(),d.project,NULL,NULL,NULL,NULL);ASSERT false;EXCEPTION WHEN no_data_found THEN NULL;END;
 FOR n IN 1..4 LOOP
  stamp:=clock_timestamp();q:=gen_random_uuid();v:=gen_random_uuid();tv:=gen_random_uuid();tq:=gen_random_uuid();
  INSERT INTO agent_task_queue VALUES(tv,card,review_id,'completed',stamp,stamp),(tq,card,lead_id,'completed',stamp,stamp);
  IF n=2 THEN candidate:=repeat('b',64); END IF;
  INSERT INTO comment(id,workspace_id,issue_id,parent_id,author_type,author_id,content,source_task_id,created_at)
   VALUES(v,d.workspace,card,NULL,'agent',review_id,'/note'||chr(10)||chr(10)||'INTERNAL-REVIEW/1 '||candidate||
   CASE WHEN n=2 THEN ' hold' ELSE ' pass' END||chr(10)||'review evidence',tv,stamp),
   (q,d.workspace,card,v,'agent',lead_id,'INTERNAL-SIGNOFF/1 '||candidate,tq,stamp);
  IF n=4 THEN ASSERT internal_signoff(who,d.project,NULL,NULL,NULL,NULL)->'pending'='[]'; EXIT; END IF;
  ASSERT internal_signoff(who,d.project,NULL,NULL,NULL,NULL)#>>'{pending,0,request_id}'=q::text;
  IF n=1 THEN prior:=q; CONTINUE;END IF;
  IF n=2 THEN
   BEGIN PERFORM internal_signoff(who,d.project,prior,1,'approve','old');ASSERT false;EXCEPTION WHEN raise_exception THEN NULL;END;
   BEGIN PERFORM internal_signoff(who,d.project,q,1,'approve','hold');ASSERT false;EXCEPTION WHEN raise_exception THEN NULL;END;
   PERFORM internal_signoff(who,d.project,q,1,'return','more evidence');
  ELSE
   BEGIN UPDATE comment SET revision=2 WHERE id=v;
    PERFORM internal_signoff(who,d.project,q,1,'approve','edit');ASSERT false;EXCEPTION WHEN raise_exception THEN NULL;END;
   BEGIN INSERT INTO comment(id,workspace_id,issue_id,parent_id,author_type,author_id,content)
     VALUES(gen_random_uuid(),d.workspace,d.issue,d.evidence,'member',d.principal,'撤销本委托');
     PERFORM internal_signoff(who,d.project,q,1,'approve','withdrawn');ASSERT false;EXCEPTION WHEN no_data_found THEN NULL;END;
   PERFORM internal_signoff(who,d.project,q,1,'approve','ok');
   PERFORM internal_signoff(who,d.project,q,1,'approve','ok');
   ASSERT internal_signoff(who,d.project,q,NULL,NULL,NULL)->>'status'='approve';
   BEGIN PERFORM internal_signoff(who,d.project,q,1,'return','changed');ASSERT false;EXCEPTION WHEN raise_exception THEN NULL;END;
  END IF;
 END LOOP;
 ASSERT (SELECT count(*)=2 FROM internal_receipt);
 ASSERT NOT EXISTS(SELECT FROM ticket);
 BEGIN UPDATE delegate_identity SET expires_at=expires_at+interval '1 second' WHERE actor=who;
  ASSERT false;EXCEPTION WHEN raise_exception THEN NULL;END;
 UPDATE delegate_identity SET active=false WHERE actor=who;
 BEGIN UPDATE delegate_identity SET active=true,expires_at=clock_timestamp()+interval '60 days' WHERE actor=who;
  ASSERT false;EXCEPTION WHEN raise_exception THEN NULL;END;
 BEGIN PERFORM internal_signoff(who,d.project,NULL,NULL,NULL,NULL);ASSERT false;EXCEPTION WHEN no_data_found THEN NULL;END;
END $$;
ROLLBACK;
SELECT 'PASS oauth, replacement, return and resubmit, revoke, receipt, replay and no ticket';
