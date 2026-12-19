\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='2s';
-- Row locks require UPDATE on one column. No grant to service logins.
GRANT SELECT(role) ON public.member TO release_guard_owner;
GRANT SELECT(workspace_id,project_id,user_id), UPDATE(added_by) ON public.project_member TO release_guard_owner;
SET LOCAL ROLE release_guard_owner;
-- Owner-only registration after independent verification of the original permission.
-- Each database belongs to one installation. No model-visible API creates either row.
CREATE TABLE IF NOT EXISTS release_guard.delegate_identity (
 actor text NOT NULL, active boolean NOT NULL DEFAULT false,
 subject uuid NOT NULL, workspace uuid NOT NULL, project uuid NOT NULL,
 expires_at timestamptz NOT NULL, PRIMARY KEY(actor,workspace,project)
);
CREATE TABLE IF NOT EXISTS release_guard.delegation (
 id uuid PRIMARY KEY, instance text NOT NULL CHECK(length(trim(instance))>0),
 principal uuid NOT NULL, delegate text NOT NULL CHECK(length(trim(delegate)) BETWEEN 1 AND 160),
 workspace uuid NOT NULL, project uuid, issue uuid NOT NULL,
 scope_kind text NOT NULL CHECK(scope_kind IN ('workspace','project','issue')),
 CHECK((scope_kind='workspace')=(project IS NULL)),
 evidence uuid UNIQUE NOT NULL, evidence_revision bigint NOT NULL CHECK(evidence_revision>0),
 evidence_sha text NOT NULL CHECK(evidence_sha ~ '^[0-9a-f]{64}$'),
 revision bigint NOT NULL CHECK(revision>0), status text NOT NULL CHECK(status IN ('active','paused','revoked')),
 actions text[] NOT NULL CHECK(cardinality(actions)>0),
 purpose text NOT NULL, resource uuid[] CHECK(cardinality(resource)>0 AND array_position(resource,NULL) IS NULL),
 by_action boolean NOT NULL, CHECK(by_action=(resource IS NULL)),
 use_limit bigint CHECK(use_limit>0), unmetered boolean NOT NULL,
 CHECK(unmetered=(use_limit IS NULL)),
 valid_from timestamptz NOT NULL, expires_at timestamptz CHECK(expires_at>valid_from),
 until_revoked boolean NOT NULL, CHECK(until_revoked=(expires_at IS NULL)),
 CHECK(delegate<>principal::text)
);
-- G8 only. Bind the identity to the original mandate, never the date of a retry.
ALTER TABLE release_guard.delegate_identity ADD COLUMN IF NOT EXISTS g8_mandate uuid
 REFERENCES release_guard.delegation(id);
CREATE OR REPLACE FUNCTION release_guard.g8_identity_default() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog SET timezone='Asia/Shanghai' AS $$
DECLARE deadline timestamptz;
BEGIN
 SELECT d.valid_from + interval '3 years' INTO STRICT deadline
 FROM release_guard.delegation d WHERE d.id=NEW.g8_mandate AND d.delegate=NEW.actor
  AND d.workspace=NEW.workspace AND d.project=NEW.project AND d.scope_kind='project'
  AND NEW.actor='oauth:'||NEW.subject::text AND d.status='active'
  AND d.purpose='internal_delivery' AND d.actions=ARRAY['delivery.signoff']
  AND d.until_revoked AND d.valid_from<=clock_timestamp() FOR SHARE NOWAIT;
 NEW.expires_at:=coalesce(NEW.expires_at,deadline);
 IF NOT isfinite(deadline) OR NEW.expires_at>deadline OR NEW.expires_at<=clock_timestamp()
 THEN RAISE EXCEPTION 'invalid G8 identity period'; END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER g8_identity_default BEFORE INSERT ON release_guard.delegate_identity
 FOR EACH ROW WHEN (NEW.g8_mandate IS NOT NULL) EXECUTE FUNCTION release_guard.g8_identity_default();

-- Operator-only entry point. The parent carries the verified project and
-- service subject. Conflicts are never upserts or extensions.
CREATE OR REPLACE FUNCTION release_guard.register_g8_identity(parent_id uuid, deadline timestamptz DEFAULT NULL)
RETURNS timestamptz LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE result timestamptz;
BEGIN
 INSERT INTO release_guard.delegate_identity(actor,active,subject,workspace,project,g8_mandate,expires_at)
 SELECT d.delegate,true,substr(d.delegate,7)::uuid,d.workspace,d.project,d.id,deadline
 FROM release_guard.delegation d WHERE d.id=parent_id AND starts_with(d.delegate,'oauth:')
 RETURNING expires_at INTO STRICT result;
 RETURN result;
END $$;
REVOKE ALL ON FUNCTION release_guard.register_g8_identity(uuid,timestamptz) FROM PUBLIC;

-- A disabled subject cannot be replaced in place to inherit old decisions.
CREATE OR REPLACE FUNCTION release_guard.retire_delegate() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='DELETE' OR NOT OLD.active OR NEW.active OR
    (to_jsonb(NEW)-'active')<>(to_jsonb(OLD)-'active')
 THEN RAISE EXCEPTION 'identity is immutable'; END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER retire_delegate BEFORE UPDATE OR DELETE ON release_guard.delegate_identity
 FOR EACH ROW EXECUTE FUNCTION release_guard.retire_delegate();
CREATE TABLE IF NOT EXISTS release_guard.delegation_request (
 request_id uuid PRIMARY KEY, parent uuid NOT NULL REFERENCES release_guard.delegation(id),
 revision bigint NOT NULL CHECK(revision>0), scope text UNIQUE NOT NULL REFERENCES release_guard.origin(scope),
 frozen jsonb NOT NULL, status text NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approve','reject','return','escalate')),
 approver text, reason text, decided_at timestamptz,
 CHECK((status='pending')=(approver IS NULL))
);
CREATE INDEX IF NOT EXISTS delegation_children ON release_guard.delegation_request(parent);

-- Lifecycle changes are strictly versioned. No mutation of terms or reset of accounting.
CREATE OR REPLACE FUNCTION release_guard.delegation_transition() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF OLD.status='revoked' OR NEW.revision<>OLD.revision+1 OR
   (to_jsonb(NEW)-'status'-'revision')<>(to_jsonb(OLD)-'status'-'revision')
 THEN RAISE EXCEPTION 'invalid delegation transition'; END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER delegation_transition BEFORE UPDATE ON release_guard.delegation
 FOR EACH ROW EXECUTE FUNCTION release_guard.delegation_transition();

-- Never rebind a pending decision or reuse an approval on changed terms.
CREATE OR REPLACE FUNCTION release_guard.request_transition() RETURNS trigger
LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
 IF TG_OP='INSERT' THEN
   IF NEW.status<>'pending' OR NEW.reason IS NOT NULL OR NEW.decided_at IS NOT NULL
     OR EXISTS(SELECT FROM release_guard.ticket t WHERE t.scope=NEW.scope)
   THEN RAISE EXCEPTION 'new request required'; END IF;
 ELSIF OLD.status<>'pending' OR NEW.status='pending'
    OR (NEW.request_id,NEW.parent,NEW.revision,NEW.scope,NEW.frozen)
      IS DISTINCT FROM (OLD.request_id,OLD.parent,OLD.revision,OLD.scope,OLD.frozen)
 THEN RAISE EXCEPTION 'immutable request'; END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER request_transition BEFORE INSERT OR UPDATE ON release_guard.delegation_request
 FOR EACH ROW EXECUTE FUNCTION release_guard.request_transition();

-- Keep viewer ACLs subordinate to current Multica project visibility.
CREATE OR REPLACE FUNCTION release_guard.member_visible(ws uuid, target uuid, actor uuid)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT EXISTS(SELECT FROM public.member m WHERE m.workspace_id=ws AND m.user_id=actor
   AND (m.role IN ('owner','admin','member') OR (m.role='guest' AND EXISTS(
     SELECT FROM public.project_member pm WHERE pm.workspace_id=ws
      AND pm.project_id=target AND pm.user_id=actor))))
$$;
REVOKE ALL ON FUNCTION release_guard.member_visible(uuid,uuid,uuid) FROM PUBLIC;

-- A dedicated source must never fall back to a healthy sibling on the same
-- card. Static installations use the original triggers and journal instead.
CREATE OR REPLACE FUNCTION release_guard.mandate_origin(d release_guard.delegation, o release_guard.origin)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT o.issue_id=d.issue AND o.config->>'workspace'=d.workspace::text
 AND o.intact AND NOT o.suspended AND o.boot=pg_postmaster_start_time()
 AND o.trigger_identity=release_guard.trigger_identity()
 AND NOT EXISTS(SELECT FROM release_guard.fault WHERE issue_id=d.issue)
 AND EXISTS(SELECT FROM release_guard.journal j
   WHERE j.scope=o.scope AND j.comment_id=d.evidence
    AND j.after_image->>'workspace'=d.workspace::text AND j.after_image->>'author'=d.principal::text
    AND j.after_image->>'kind'='member' AND j.after_image->>'revision'=d.evidence_revision::text
    AND j.after_image->>'sha'=d.evidence_sha AND j.after_image->>'deleted' IS NULL
    AND (j.event='baseline' OR j.event IN ('INSERT','UPDATE') AND o.config ? 'decision_id'))
 AND CASE WHEN o.scope='mandate_source_'||replace(d.evidence::text,'-','') THEN
   o.config->>'evidence'=d.evidence::text AND o.config->>'evidence_revision'=d.evidence_revision::text
   AND o.config->>'evidence_sha'=d.evidence_sha AND NOT o.config ? 'decision_id'
   AND EXISTS(SELECT FROM guard_evidence.native_workspace w WHERE w.workspace_id=d.workspace
     AND d.issue<>ALL(w.excluded) AND w.fingerprint=o.config->>'capture_fingerprint'
     AND w.fingerprint=release_guard.extra_identity(w.workspace_id))
 ELSE
   o.config ? 'decision_id' AND o.config->>'issue'=d.issue::text
   AND o.config->>'auto_bound' IS DISTINCT FROM 'true' AND NOT o.config ? 'capture_fingerprint'
   AND NOT starts_with(o.scope,'mandate_source_')
   AND NOT EXISTS(SELECT FROM release_guard.origin dedicated
     WHERE dedicated.scope='mandate_source_'||replace(d.evidence::text,'-',''))
   AND NOT EXISTS(SELECT FROM guard_evidence.native_workspace w
     WHERE w.workspace_id=d.workspace AND d.issue<>ALL(w.excluded))
 END
$$;
REVOKE ALL ON FUNCTION release_guard.mandate_origin(release_guard.delegation,release_guard.origin) FROM PUBLIC;

-- Read and write paths share the same mandate-specific hold. Never use a
-- sibling's comments as stop signals. An edited/deleted direct reply cannot
-- clear an earlier stop: the journal retains metadata, not its original text.
CREATE OR REPLACE FUNCTION release_guard.mandate_live(d release_guard.delegation, target uuid)
RETURNS boolean LANGUAGE sql STABLE SET search_path=pg_catalog AS $$
 SELECT EXISTS(
  SELECT FROM release_guard.delegate_identity a
  JOIN public.member owner ON owner.workspace_id=d.workspace AND owner.user_id=d.principal
  JOIN public.issue src ON src.id=d.issue AND src.workspace_id=d.workspace
  JOIN public.project sp ON sp.id=src.project_id AND sp.workspace_id=d.workspace
  JOIN public.comment e ON e.id=d.evidence AND e.workspace_id=d.workspace AND e.issue_id=d.issue
  WHERE a.actor=d.delegate AND a.workspace=d.workspace AND a.project=target AND a.active
   AND a.expires_at>clock_timestamp() AND a.subject<>d.principal AND owner.role IN ('owner','admin')
   AND sp.archived_at IS NULL AND sp.visibility='workspace'
   AND (d.scope_kind='workspace' OR sp.id=d.project)
   AND CASE WHEN starts_with(a.actor,'oauth:') THEN
      a.g8_mandate=d.id
      AND a.actor='oauth:'||a.subject::text AND d.scope_kind='project' AND d.project=target
      AND d.actions=ARRAY['delivery.signoff'] AND d.purpose='internal_delivery'
      AND d.by_action AND d.unmetered AND d.until_revoked
      AND NOT EXISTS(SELECT FROM public.member n WHERE n.user_id=a.subject)
    ELSE release_guard.member_visible(d.workspace,target,a.subject) END
   AND e.revision=d.evidence_revision AND e.deleted_at IS NULL AND e.author_type='member'
   AND e.author_id=d.principal AND encode(sha256(convert_to(e.content,'UTF8')),'hex')=d.evidence_sha
   -- A reply can inherit only a dedicated, unchanged root. An older
   -- unbound edit cannot be distinguished from a change of terms.
   AND (e.parent_id IS NULL OR EXISTS(
     SELECT FROM public.comment q WHERE q.id=e.parent_id AND q.parent_id IS NULL
      AND q.workspace_id=d.workspace AND q.issue_id=d.issue AND q.type='comment'
      AND q.deleted_at IS NULL AND q.revision=1 AND q.created_at<=e.created_at
      AND NOT EXISTS(SELECT FROM public.comment other JOIN release_guard.delegation sibling
        ON sibling.evidence=other.id WHERE other.parent_id=q.id AND sibling.id<>d.id)))
   AND EXISTS(SELECT FROM release_guard.origin o WHERE o.issue_id=d.issue
     AND release_guard.mandate_origin(d,o))
   AND NOT EXISTS(
     SELECT FROM public.comment r WHERE r.issue_id=d.issue AND r.workspace_id=d.workspace
      AND r.parent_id IN (d.evidence,e.parent_id) AND r.id<>e.id AND r.author_type='member' AND r.author_id=d.principal
      AND (r.deleted_at IS NOT NULL OR r.revision<>1 OR
        (release_guard.native_answer(r.content,'stop',NULL)<>'neutral'
         AND r.content !~ '^[[:space:]]*不(撤销|暂停)(本委托|本次委托)?[。！![:space:]]*$')))
   AND NOT EXISTS(
     SELECT FROM release_guard.journal j JOIN release_guard.origin o ON o.scope=j.scope
     WHERE o.issue_id=d.issue AND j.prior->>'parent' IN (d.evidence::text,e.parent_id::text) AND j.comment_id<>e.id
      AND j.prior->>'kind'='member' AND j.prior->>'author'=d.principal::text)
 )
$$;
REVOKE ALL ON FUNCTION release_guard.mandate_live(release_guard.delegation,uuid) FROM PUBLIC;

CREATE OR REPLACE FUNCTION release_guard.check_delegation(binding text)
RETURNS release_guard.delegation LANGUAGE plpgsql SET search_path=pg_catalog AS $$
DECLARE d release_guard.delegation; c jsonb;
BEGIN
 SELECT o.config INTO STRICT c FROM release_guard.origin o WHERE o.scope=binding
   AND o.intact AND NOT o.suspended AND o.boot=pg_postmaster_start_time()
   AND o.trigger_identity=release_guard.trigger_identity()
   AND NOT EXISTS(SELECT FROM release_guard.fault WHERE issue_id=o.issue_id)
   FOR UPDATE NOWAIT;
 -- A wider mandate must have its own live, journalled source. Lock it against edits.
 PERFORM FROM release_guard.origin source
 JOIN release_guard.delegation parent ON parent.issue=source.issue_id
 WHERE parent.id=(c->>'delegation_id')::uuid AND release_guard.mandate_origin(parent,source)
 FOR UPDATE OF source NOWAIT;
 IF NOT FOUND THEN RAISE NO_DATA_FOUND USING MESSAGE='untracked delegation source'; END IF;
 SELECT p.* INTO STRICT d FROM release_guard.delegation p
 JOIN release_guard.delegation_request r ON r.parent=p.id AND r.revision=p.revision
 JOIN release_guard.delegate_identity a ON a.actor=p.delegate AND a.active AND a.workspace=p.workspace
    AND a.project::text=c->>'project' AND a.expires_at>clock_timestamp() AND a.subject<>p.principal
    AND a.subject::text NOT IN (c->>'agent',c->>'reviewer')
 JOIN public.member delegate_member ON delegate_member.workspace_id=p.workspace AND delegate_member.user_id=a.subject
 JOIN public.issue src ON src.id=p.issue AND src.workspace_id=p.workspace
 JOIN public.project sp ON sp.id=src.project_id AND sp.workspace_id=p.workspace
 JOIN public.issue i ON i.id::text=c->>'issue' AND i.project_id::text=c->>'project' AND i.workspace_id=p.workspace
 JOIN public.project j ON j.id=i.project_id AND j.workspace_id=p.workspace AND j.archived_at IS NULL
 JOIN public.member m ON m.workspace_id=p.workspace AND m.user_id=p.principal
 WHERE NOT starts_with(p.delegate,'oauth:') AND r.scope=binding AND r.frozen=c AND c->>'delegation_id'=p.id::text
 AND p.instance=c->>'instance_id' AND p.status='active' AND clock_timestamp()>=p.valid_from AND (p.until_revoked OR clock_timestamp()<p.expires_at)
 AND release_guard.mandate_live(p,i.project_id)
 AND c->>'approver'=p.principal::text AND c->>'reviewer'<>p.principal::text
 AND c->>'agent'<>p.principal::text AND c->'formal'->>'id' IS NOT NULL
 AND c->>'workspace'=p.workspace::text AND (p.scope_kind='workspace' OR i.project_id=p.project)
 AND (p.scope_kind<>'issue' OR i.id=p.issue)
 AND j.visibility='workspace' AND i.status='in_progress'
 AND i.assignee_type='agent' AND i.assignee_id::text=c->>'agent'
 AND EXISTS(SELECT FROM public.agent a WHERE a.id=i.assignee_id AND a.workspace_id=p.workspace AND a.archived_at IS NULL)
 AND c->>'purpose'=p.purpose AND c->>'action'=ANY(p.actions)

 AND c->>'adapter'='external_effect' AND c->>'level'='2' AND c->>'independent'='true'
 AND coalesce(c->'impacts','[]'::jsonb)='[]'::jsonb AND c->>'agent'<>p.delegate AND c->>'reviewer'<>p.delegate
 AND c->>'agent'<>c->>'reviewer' AND c->>'candidate' IS NOT NULL
 AND c->>'decision_id' IS NOT NULL AND c->'review_ref'->>'id' IS NOT NULL
 AND (c->>'valid_from')::timestamptz>=p.valid_from AND (p.until_revoked OR (c->>'valid_until')::timestamptz<=p.expires_at)
 AND (p.unmetered OR (c->>'max_uses')::bigint BETWEEN 1 AND p.use_limit)
 AND jsonb_array_length(c->'executions')>0 AND (p.by_action OR (c->'executions') <@ to_jsonb(p.resource))
 AND (release_guard.proof(binding)->>'valid')='true'
 AND EXISTS (SELECT FROM public.comment review JOIN public.agent_task_queue task ON task.id=review.source_task_id
   WHERE review.id::text=c#>>'{review_ref,id}' AND review.issue_id=i.id AND review.workspace_id=p.workspace
   AND review.author_type='agent' AND review.author_id::text=c->>'reviewer' AND review.deleted_at IS NULL
   AND review.revision::text=c#>>'{review_ref,revision}' AND task.issue_id=i.id AND task.status='completed'
   AND task.agent_id=review.author_id AND encode(sha256(convert_to(review.content,'UTF8')),'hex')=c#>>'{review_ref,sha}')
 FOR UPDATE OF p NOWAIT FOR SHARE OF m,i,j,a,delegate_member,src,sp NOWAIT;
 -- Keep the live guest grant until this transaction finishes. A concurrent
 -- membership removal must either win first or wait for this operation.
 IF EXISTS(SELECT FROM public.member m JOIN release_guard.delegate_identity a
   ON a.subject=m.user_id AND a.workspace=m.workspace_id WHERE a.actor=d.delegate
   AND a.workspace=d.workspace AND a.project=(c->>'project')::uuid AND m.role='guest') THEN
  PERFORM FROM public.project_member pm JOIN release_guard.delegate_identity a
   ON a.subject=pm.user_id AND a.workspace=pm.workspace_id AND a.project=pm.project_id
   WHERE a.actor=d.delegate AND a.workspace=d.workspace AND a.project=(c->>'project')::uuid
   FOR SHARE OF pm NOWAIT;
  IF NOT FOUND THEN RAISE NO_DATA_FOUND; END IF;
 END IF;
 RETURN d;
END $$;

CREATE OR REPLACE FUNCTION release_guard.decide_delegation(actor text, request_id uuid, revision bigint, choice text, reason text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog SET lock_timeout='500ms' AS $$
DECLARE r release_guard.delegation_request; d release_guard.delegation;
BEGIN
 SELECT q.* INTO STRICT r FROM release_guard.delegation_request q WHERE q.request_id=$2 AND q.revision=$3 FOR UPDATE NOWAIT;
 PERFORM FROM guard_evidence.grant_record WHERE logical_id=r.frozen->>'decision_id' FOR SHARE NOWAIT;
 IF NOT FOUND THEN RAISE EXCEPTION 'missing authority'; END IF;
 d:=release_guard.check_delegation(r.scope);
 IF actor IS DISTINCT FROM d.delegate OR choice IS NULL OR choice NOT IN ('approve','reject','return','escalate')
    OR reason IS NULL OR length(trim(reason)) NOT BETWEEN 1 AND 512
 THEN RAISE EXCEPTION 'invalid decision'; END IF;
 IF r.status='pending' THEN
  UPDATE release_guard.delegation_request q SET status=$4,reason=$5,approver=$1,decided_at=clock_timestamp()
  WHERE q.request_id=$2;
 ELSIF r.status<>choice OR r.reason IS DISTINCT FROM reason OR r.approver<>actor THEN
  RAISE EXCEPTION 'conflicting decision';
 END IF;
 RETURN jsonb_build_object('request_id',$2,'revision',$3,'status',$4);
END $$;

CREATE OR REPLACE FUNCTION release_guard.guard_delegated_ticket() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE d release_guard.delegation; occupied bigint;
BEGIN
 IF NOT EXISTS(SELECT FROM release_guard.origin o WHERE o.scope=NEW.scope AND o.config ? 'delegation_id')
 AND NOT EXISTS(SELECT FROM release_guard.delegation_request r WHERE r.scope=NEW.scope) THEN RETURN NEW; END IF;
 d:=release_guard.check_delegation(NEW.scope);
 PERFORM FROM release_guard.delegation_request r WHERE r.scope=NEW.scope AND r.status='approve'
 AND r.approver=d.delegate AND r.frozen->>'decision_id'=NEW.decision_id FOR SHARE NOWAIT;
 IF NOT FOUND OR (NOT d.by_action AND (NEW.execution=ANY(d.resource)) IS NOT TRUE) THEN RAISE EXCEPTION 'no delegation'; END IF;
 IF d.unmetered THEN RETURN NEW; END IF;
 SELECT count(*) INTO occupied FROM release_guard.ticket t JOIN release_guard.delegation_request r USING(scope)
 WHERE r.parent=d.id AND t.execution<>NEW.execution AND (t.used_at IS NOT NULL OR t.expires_at>clock_timestamp());
 IF occupied>=d.use_limit THEN RAISE EXCEPTION 'delegation limit'; END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER guard_delegated_ticket BEFORE INSERT OR UPDATE ON release_guard.ticket
 FOR EACH ROW EXECUTE FUNCTION release_guard.guard_delegated_ticket();
CREATE OR REPLACE FUNCTION release_guard.delegation_status(binding text, viewer uuid)
RETURNS jsonb LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT coalesce(jsonb_agg(jsonb_build_object(
 'scope',r.scope,'parent_id',d.id,'principal',d.principal,'delegate',d.delegate,'approver',r.approver,
 'status',CASE WHEN d.status<>'active' THEN d.status WHEN d.revision<>r.revision THEN 'retired'
 WHEN d.expires_at<=now() THEN 'expired' ELSE r.status END,
 'revision',r.revision,'expires_at',d.expires_at,'scope_kind',d.scope_kind,'use_limit',d.use_limit,
 'unmetered',d.unmetered,'until_revoked',d.until_revoked,'executor',r.frozen->>'agent',
 'reason_code',NULLIF(r.status,'pending'),
 'reserved',v.reserved,'consumed',v.consumed,'remaining',d.use_limit-v.reserved-v.consumed,
 'evidence',d.evidence,'execution_id',(SELECT execution FROM release_guard.execution WHERE scope=binding ORDER BY committed_at DESC LIMIT 1),
 'impact',CASE WHEN d.status<>'active' OR d.revision<>r.revision OR d.expires_at<=now()
 OR NOT release_guard.mandate_live(d,p.id)
 THEN '停止新执行，按原号核对在途' ELSE '执行前须核原件与剩余额度' END,'request_id',r.request_id,'decision_id',r.frozen->>'decision_id')),'[]'::jsonb)
 FROM release_guard.delegation_request r JOIN release_guard.delegation d ON r.parent=d.id
 JOIN public.project p ON p.id::text=r.frozen->>'project' AND p.workspace_id=d.workspace AND p.visibility='workspace' AND p.archived_at IS NULL
 JOIN public.issue i ON i.id::text=r.frozen->>'issue' AND i.project_id=p.id AND i.workspace_id=d.workspace
 JOIN release_guard.origin o ON o.scope=r.scope AND o.issue_id=i.id AND o.config=r.frozen
 CROSS JOIN LATERAL (SELECT count(*) FILTER(WHERE t.used_at IS NULL AND t.expires_at>now()) reserved,
 count(*) FILTER(WHERE t.used_at IS NOT NULL) consumed FROM release_guard.ticket t
 JOIN release_guard.delegation_request x USING(scope) WHERE x.parent=d.id) v
 WHERE r.scope=binding AND NOT EXISTS (
  SELECT FROM release_guard.delegation_request other WHERE other.parent=d.id
   AND (release_guard.can_read(other.scope,viewer,'board') IS NOT TRUE
    OR NOT release_guard.member_visible(d.workspace,(other.frozen->>'project')::uuid,viewer)))
 AND release_guard.can_read(binding,viewer,'board')
 AND d.workspace::text=r.frozen->>'workspace' AND (d.scope_kind='workspace' OR d.project=p.id) AND (d.scope_kind<>'issue' OR d.issue=i.id)
 AND release_guard.member_visible(d.workspace,p.id,viewer)
$$;
REVOKE ALL ON FUNCTION release_guard.decide_delegation(text,uuid,bigint,text,text),release_guard.delegation_status(text,uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.decide_delegation(text,uuid,bigint,text,text) TO release_guard_reader;
GRANT EXECUTE ON FUNCTION release_guard.delegation_status(text,uuid) TO release_guard_board;
COMMIT;
