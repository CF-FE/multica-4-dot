-- Disposable tests only.
SET search_path=release_guard,public;
INSERT INTO member(workspace_id,user_id) SELECT workspace_id,'e4bbeb4b-52ec-44bd-94c1-0795c376ed05' FROM issue LIMIT 1;
INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content)
 SELECT gen_random_uuid(),workspace_id,task_issue.issue_id,'member','e4bbeb4b-52ec-44bd-94c1-0795c376ed05','verified' FROM task_token t JOIN agent_task_queue task_issue ON task_issue.id=t.task_id WHERE t.task_id::text LIKE '9999%';
INSERT INTO delegation SELECT gen_random_uuid(),'tencent',author_id,'cloud-dot',c.workspace_id,i.project_id,c.issue_id,'issue',c.id,c.revision,
 encode(sha256(convert_to(c.content,'UTF8')),'hex'),1,'active',ARRAY['recording.claim','cover.claim'],'dry_run',
 ARRAY(SELECT jsonb_array_elements_text(config->'executions')::uuid FROM origin WHERE scope IN ('test.recording.claim','test.cover.claim')),
 false,2,false,'2020-01-01','2100-01-01',false
 FROM comment c JOIN issue i ON i.id=c.issue_id WHERE c.content='verified';
INSERT INTO delegate_identity SELECT delegate,true,gen_random_uuid(),workspace,project,expires_at FROM delegation;
INSERT INTO member(workspace_id,user_id) SELECT workspace,subject FROM delegate_identity;
UPDATE member SET role='owner' WHERE user_id IN (SELECT principal FROM delegation);
UPDATE member SET role='member' WHERE user_id IN (SELECT subject FROM delegate_identity);
UPDATE origin SET config=config||jsonb_build_object('instance_id','tencent','delegation_id',(SELECT id FROM delegation))
 WHERE scope IN ('test.recording.claim','test.cover.claim','test.media.publish');
INSERT INTO delegation_request(request_id,parent,revision,scope,frozen)
 SELECT gen_random_uuid(),d.id,1,o.scope,o.config FROM origin o CROSS JOIN delegation d WHERE o.config ? 'delegation_id';
INSERT INTO viewer_acl SELECT scope,'board',principal,workspace,project,issue FROM delegation_request r JOIN delegation d ON r.parent=d.id;
