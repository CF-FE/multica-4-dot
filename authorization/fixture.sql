-- Synthetic database only. Never run against an existing workspace.
\set ON_ERROR_STOP on
DO $$ BEGIN IF current_database() <> 'synthetic' THEN RAISE EXCEPTION 'fixture only'; END IF; END $$;
CREATE TABLE public.issue(id uuid primary key,workspace_id uuid,project_id uuid,assignee_type text,assignee_id uuid,status text,revision bigint);
CREATE TABLE public.project(id uuid primary key,workspace_id uuid,lead_type text,lead_id uuid,visibility text,archived_at timestamptz);
CREATE TABLE public.comment(id uuid primary key,workspace_id uuid,issue_id uuid,parent_id uuid,author_type text,author_id uuid,source_task_id uuid,type text default 'comment',created_at timestamptz default now(),updated_at timestamptz default now(),revision bigint default 1,deleted_at timestamptz,content text not null, unused text);
CREATE TABLE public.agent_task_queue (id uuid primary key,issue_id uuid,agent_id uuid,status text,started_at timestamptz,completed_at timestamptz);
CREATE TABLE public.task_token(id uuid default gen_random_uuid(),token_hash text,task_id uuid,workspace_id uuid,user_id uuid,agent_id uuid,expires_at timestamptz);
INSERT INTO public.issue VALUES ('01a22d2f-8464-7f12-a083-6c92e2bb12c9','e25be43b-82b6-419d-9085-bb5c5700b1af','be3d81b3-9bbd-4b58-98f6-6180911cea96','agent','24b84d8a-54b6-4a42-8bf1-221ee61930cd','in_progress',1);
INSERT INTO public.project SELECT project_id,workspace_id,'agent',assignee_id,'workspace',NULL FROM public.issue;
INSERT INTO public.agent_task_queue SELECT '77777777-7777-4777-8777-777777777777',id,assignee_id,'running',now(),NULL FROM public.issue;
INSERT INTO public.task_token(token_hash,task_id,workspace_id,user_id,agent_id,expires_at) SELECT 'fixture',q.id,i.workspace_id,gen_random_uuid(),q.agent_id,now()+interval '1 day' FROM public.agent_task_queue q,public.issue i;
INSERT INTO public.comment(id,workspace_id,issue_id,author_type,author_id,content)
SELECT gen_random_uuid(),workspace_id,id,'agent',assignee_id,'ordinary' FROM public.issue;
CREATE TABLE public.project_member(workspace_id uuid,project_id uuid,user_id uuid,added_by uuid,created_at timestamptz DEFAULT now());
CREATE TABLE public.member(id uuid default gen_random_uuid(),workspace_id uuid,user_id uuid,role text,created_at timestamptz DEFAULT now()-interval '1 day');
CREATE TABLE public.agent(id uuid primary key,workspace_id uuid,owner_id uuid,archived_at timestamptz);
CREATE TABLE public.attachment(id uuid primary key,workspace_id uuid,issue_id uuid,comment_id uuid,url text,size_bytes bigint);
INSERT INTO public.agent SELECT assignee_id,workspace_id,NULL,NULL FROM public.issue;
INSERT INTO public.attachment SELECT '01a27dde-f74f-7b6f-8aa7-917d855fa8d4',workspace_id,id,NULL,'fixture',0 FROM public.issue;
INSERT INTO public.issue SELECT '11111111-1111-4111-8111-111111111111',workspace_id,'22222222-2222-4222-8222-222222222222',assignee_type,assignee_id,status,1 FROM public.issue;
INSERT INTO public.project SELECT project_id,workspace_id,'agent',assignee_id,'workspace',NULL FROM public.issue WHERE id='11111111-1111-4111-8111-111111111111';
INSERT INTO public.agent_task_queue SELECT '99999999-9999-4999-8999-999999999999',id,assignee_id,'running',now(),NULL FROM public.issue WHERE id='11111111-1111-4111-8111-111111111111';
INSERT INTO public.task_token(token_hash,task_id,workspace_id,user_id,agent_id,expires_at)
 SELECT encode(sha256('fixture2'::bytea),'hex'),'99999999-9999-4999-8999-999999999999',workspace_id,gen_random_uuid(),assignee_id,now()+interval '1 day' FROM public.issue WHERE id='11111111-1111-4111-8111-111111111111';
INSERT INTO public.member(workspace_id,user_id) SELECT workspace_id,user_id FROM public.task_token;
