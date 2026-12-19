-- Project-scoped confidential identity. No grant, ticket or formal acceptance.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL ROLE release_guard_owner;
CREATE UNIQUE INDEX IF NOT EXISTS oauth_subject ON release_guard.delegate_identity(subject)
 WHERE actor LIKE 'oauth:%';
CREATE UNIQUE INDEX IF NOT EXISTS oauth_actor ON release_guard.delegate_identity(actor)
 WHERE actor LIKE 'oauth:%';
CREATE TABLE IF NOT EXISTS release_guard.internal_receipt(
 request_id uuid PRIMARY KEY, revision bigint NOT NULL CHECK(revision=1),
 parent uuid NOT NULL REFERENCES release_guard.delegation(id), parent_revision bigint NOT NULL,
 actor text NOT NULL, issue_id uuid NOT NULL, reviewer uuid NOT NULL, review_id uuid NOT NULL,
 candidate text NOT NULL, choice text NOT NULL CHECK(choice IN ('approve','return','escalate')),
 reason text NOT NULL, decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(parent,review_id)
);

CREATE UNIQUE INDEX IF NOT EXISTS signoff_final ON release_guard.internal_receipt(parent,issue_id,candidate)
 WHERE choice IN ('approve','escalate');

-- A completed project lead Run requests a decision directly under an independent
-- review. Both markers bind the same manifest digest. Evidence stays in Multica.
CREATE OR REPLACE FUNCTION release_guard.internal_items(d release_guard.delegation, wanted uuid)
RETURNS TABLE(request_id uuid, issue_id uuid, candidate text, review_id uuid, reviewer uuid, submitted timestamptz, review_pass boolean)
LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT q.id,i.id,split_part(body.request,' ',2),v.id,v.author_id,q.created_at,
  split_part(body.review,chr(10),1)='INTERNAL-REVIEW/1 '||split_part(body.request,' ',2)||' pass'
 FROM public.project p JOIN public.issue i ON i.project_id=p.id AND i.workspace_id=p.workspace_id
 JOIN public.comment q ON q.issue_id=i.id AND q.workspace_id=p.workspace_id
 JOIN public.comment v ON v.id=q.parent_id AND v.issue_id=i.id AND v.workspace_id=p.workspace_id
 JOIN public.agent_task_queue tq ON tq.id=q.source_task_id AND tq.issue_id=i.id AND tq.agent_id=q.author_id
 JOIN public.agent_task_queue tv ON tv.id=v.source_task_id AND tv.issue_id=i.id AND tv.agent_id=v.author_id
 JOIN public.agent lead ON lead.id=q.author_id AND lead.workspace_id=p.workspace_id
 JOIN public.agent reviewer ON reviewer.id=v.author_id AND reviewer.workspace_id=p.workspace_id
 CROSS JOIN LATERAL (SELECT regexp_replace(q.content,'^/note[[:space:]]+','') request,
  regexp_replace(v.content,'^/note[[:space:]]+','') review) body
 WHERE p.id=d.project AND p.workspace_id=d.workspace AND p.archived_at IS NULL AND p.visibility='workspace'
 AND p.lead_type='agent' AND q.author_id=p.lead_id AND q.author_id<>v.author_id
 AND lead.archived_at IS NULL AND reviewer.archived_at IS NULL
 AND i.status IN ('in_progress','in_review') AND (wanted IS NULL OR q.id=wanted)
 AND tq.status='completed' AND tv.status='completed' AND tv.completed_at<=q.created_at
 AND q.author_type='agent' AND v.author_type='agent' AND q.type='comment' AND v.type='comment'
 AND q.revision=1 AND v.revision=1 AND q.deleted_at IS NULL AND v.deleted_at IS NULL
 AND v.created_at BETWEEN tv.started_at AND tv.completed_at
 AND q.created_at BETWEEN tq.started_at AND tq.completed_at
 AND q.created_at>=d.valid_from AND q.created_at>=v.created_at
 AND body.request ~ '^INTERNAL-SIGNOFF/1 [0-9a-f]{64}$'
 AND split_part(body.review,chr(10),1) IN ('INTERNAL-REVIEW/1 '||split_part(body.request,' ',2)||' pass',
   'INTERNAL-REVIEW/1 '||split_part(body.request,' ',2)||' hold')
 AND strpos(body.review,chr(10))>0 AND btrim(substr(body.review,strpos(body.review,chr(10))+1))<>''
 AND NOT EXISTS(SELECT FROM public.comment newer WHERE newer.issue_id=i.id AND newer.workspace_id=p.workspace_id
   AND newer.author_type='agent' AND newer.author_id=p.lead_id AND newer.id<>q.id AND newer.created_at>=q.created_at
   AND regexp_replace(newer.content,'^/note[[:space:]]+','') LIKE 'INTERNAL-SIGNOFF/1 %')
 AND NOT EXISTS(SELECT FROM release_guard.internal_receipt r WHERE r.parent=d.id AND r.issue_id=i.id
   AND (r.review_id=v.id OR (r.candidate=split_part(body.request,' ',2)
    AND (r.choice<>'return' OR v.created_at<=r.decided_at))))
 AND NOT EXISTS(SELECT FROM public.comment stop WHERE stop.issue_id=i.id AND stop.workspace_id=p.workspace_id
  AND stop.parent_id IN (q.id,v.id) AND stop.id<>q.id
  AND ((stop.author_type='member' AND stop.author_id=d.principal)
    OR (stop.author_type='agent' AND stop.author_id IN (q.author_id,v.author_id)))
  AND release_guard.native_answer(stop.content,'stop',NULL)<>'neutral')
$$;

CREATE OR REPLACE FUNCTION release_guard.internal_signoff(who text, project_id uuid, wanted uuid,
 rev bigint, decision text, explanation text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET lock_timeout='500ms' AS $$
DECLARE d release_guard.delegation; receipt release_guard.internal_receipt; pending jsonb;
BEGIN
 SELECT p.* INTO STRICT d FROM release_guard.delegation p
 JOIN release_guard.delegate_identity a ON a.workspace=p.workspace AND a.actor=p.delegate AND a.project=p.project
 JOIN public.member m ON m.workspace_id=p.workspace AND m.user_id=p.principal
 JOIN public.issue src ON src.id=p.issue AND src.workspace_id=p.workspace
 JOIN public.project j ON j.id=p.project AND j.workspace_id=p.workspace
 JOIN release_guard.origin o ON o.issue_id=p.issue AND o.scope='mandate_source_'||replace(p.evidence::text,'-','')
 WHERE p.project=$2 AND p.delegate=who AND starts_with(who,'oauth:') AND p.status='active'
 AND p.valid_from<=clock_timestamp() AND release_guard.mandate_origin(p,o)
 AND release_guard.mandate_live(p,p.project)
 FOR UPDATE OF p,o NOWAIT FOR SHARE OF a,m,src,j NOWAIT;
 IF wanted IS NULL THEN
  IF decision IS NOT NULL THEN RAISE EXCEPTION 'missing request'; END IF;
  SELECT coalesce(jsonb_agg(to_jsonb(t) ORDER BY t.submitted,t.request_id),'[]') INTO pending
  FROM (SELECT x.* FROM release_guard.internal_items(d,NULL) x

   ORDER BY x.submitted,x.request_id LIMIT 21) t;
  RETURN jsonb_build_object('state','active','project_id',d.project,'source',d.evidence,
   'revision',d.revision,'action','delivery.signoff','execution',false,'until_revoked',d.until_revoked,
   'identity_expires_at',(SELECT a.expires_at FROM release_guard.delegate_identity a
     WHERE a.actor=who AND a.project=d.project AND a.workspace=d.workspace),
   'pending',pending-20,'more',jsonb_array_length(pending)>20);
 END IF;
 SELECT * INTO receipt FROM release_guard.internal_receipt r WHERE r.request_id=wanted
  AND r.parent=d.id AND r.actor=who;
 IF decision IS NULL THEN
  IF NOT FOUND THEN RAISE EXCEPTION 'no receipt'; END IF;
  RETURN jsonb_build_object('request_id',wanted,'revision',receipt.revision,'status',receipt.choice,
    'candidate',receipt.candidate,'issue_id',receipt.issue_id,'decided_at',receipt.decided_at);
 END IF;
 IF rev IS DISTINCT FROM 1 OR decision NOT IN ('approve','return','escalate')
    OR explanation IS NULL OR length(trim(explanation)) NOT BETWEEN 1 AND 512 THEN RAISE EXCEPTION 'scope'; END IF;
 IF receipt.request_id IS NOT NULL THEN
  IF receipt.choice<>decision OR receipt.reason<>explanation OR receipt.parent_revision<>d.revision
  THEN RAISE EXCEPTION 'conflict'; END IF;
 ELSE
  INSERT INTO release_guard.internal_receipt(request_id,revision,parent,parent_revision,actor,
   issue_id,reviewer,review_id,candidate,choice,reason)
  SELECT wanted,rev,d.id,d.revision,who,x.issue_id,x.reviewer,x.review_id,x.candidate,decision,explanation
  FROM release_guard.internal_items(d,wanted) x WHERE decision<>'approve' OR x.review_pass;
  IF NOT FOUND THEN RAISE EXCEPTION 'not eligible'; END IF;
 END IF;
 RETURN jsonb_build_object('request_id',wanted,'revision',rev,'status',decision);
END $$;
REVOKE ALL ON FUNCTION release_guard.internal_items(release_guard.delegation,uuid),
 release_guard.internal_signoff(text,uuid,uuid,bigint,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.internal_signoff(text,uuid,uuid,bigint,text,text) TO release_guard_reader;
COMMIT;
