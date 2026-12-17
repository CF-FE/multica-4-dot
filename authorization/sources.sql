\set ON_ERROR_STOP on
BEGIN;
GRANT USAGE ON SCHEMA guard_evidence TO release_guard_owner;
GRANT SELECT, UPDATE(logical_id) ON guard_evidence.grant_record TO release_guard_owner;
SET LOCAL ROLE release_guard_owner;
-- The deployment registry is the only selector. Never resolve a source by availability.
CREATE TABLE release_guard.sources (
 scope text PRIMARY KEY REFERENCES release_guard.origin(scope),
 logical_id text UNIQUE NOT NULL, source_id uuid UNIQUE NOT NULL,
 authority text NOT NULL CHECK (authority IN ('multica','guard_signed')),
 revision bigint NOT NULL CHECK(revision>0),
 evidence text NOT NULL CHECK(evidence ~ '^[a-f0-9]{64}$'),
 target jsonb NOT NULL UNIQUE
);
INSERT INTO release_guard.sources
 SELECT scope,config->>'decision_id',
 CASE WHEN config ? 'formal' THEN (config#>>'{formal,id}')::uuid ELSE
  coalesce((config->>'authorization_source')::uuid, (SELECT key::uuid FROM jsonb_each(config->'anchors') WHERE value->>0='member')) END,
 CASE WHEN config ? 'formal' THEN 'guard_signed' ELSE 'multica' END,
 CASE WHEN config ? 'formal' THEN (config#>>'{formal,revision}')::bigint ELSE 1 END,
 CASE WHEN config ? 'formal' THEN config#>>'{formal,sha}' ELSE
  coalesce(config->'anchors'->(config->>'authorization_source')->>2, (SELECT value->>2 FROM jsonb_each(config->'anchors') WHERE value->>0='member')) END,
 jsonb_build_array(config->'workspace',config->'project',issue_id,config->'action',config->'candidate',config->'purpose')
 FROM release_guard.origin;
CREATE FUNCTION release_guard.proof(binding text) RETURNS jsonb
LANGUAGE plpgsql STABLE SET search_path=pg_catalog AS $$
DECLARE s release_guard.sources; cfg jsonb; rev bigint; sha text; valid boolean:=false;
BEGIN
 SELECT * INTO STRICT s FROM release_guard.sources WHERE scope=binding;
 SELECT config INTO STRICT cfg FROM release_guard.origin WHERE scope=binding AND config->>'decision_id'=s.logical_id;
 IF s.authority='multica' AND NOT cfg ? 'formal' THEN
  SELECT c.revision,encode(sha256(convert_to(c.content,'UTF8')),'hex'),
     c.deleted_at IS NULL AND c.author_type='member' AND c.author_id=(cfg->'anchors'->(s.source_id::text)->>1)::uuid
  INTO rev,sha,valid FROM public.comment c WHERE c.id=s.source_id AND c.issue_id=(cfg->>'issue')::uuid
   AND c.workspace_id=(cfg->>'workspace')::uuid;
 ELSIF s.authority='guard_signed' AND cfg ? 'formal'
    AND s.source_id::text=cfg#>>'{formal,id}' AND s.revision=(cfg#>>'{formal,revision}')::bigint
    AND s.evidence=cfg#>>'{formal,sha}' THEN
  SELECT g.revision,g.evidence_sha256,g.state='active' AND g.payload=(
   SELECT jsonb_object_agg(k,cfg->k) FROM unnest(ARRAY['workspace','project','issue','agent','action','purpose',
    'candidate','policy','level','independent','max_uses','valid_from','valid_until','approver']) k)
   AND cfg->>'valid_until' IS NOT NULL AND cfg->>'approver'<>cfg->>'agent'
   AND (cfg->'authorizers') ? (cfg->>'approver')
   INTO rev,sha,valid FROM guard_evidence.grant_record g
   WHERE g.logical_id=s.logical_id AND g.source_id::text=s.source_id::text;
 END IF;
 IF cfg->>'auto_bound'='true' THEN
   valid:=valid AND release_guard.native_authority(cfg);
 END IF;
 RETURN jsonb_build_object('authority',s.authority,'logical_id',s.logical_id,'source_id',s.source_id,
   'source_revision',rev,'valid',coalesce(valid AND rev=s.revision AND sha=s.evidence,false),'sha',sha);
END $$;
CREATE FUNCTION release_guard.source_info(binding text) RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog AS $$
 SELECT release_guard.proof(binding)-'sha'-'valid'
$$;
GRANT EXECUTE ON FUNCTION release_guard.source_info(text) TO release_guard_board;
CREATE VIEW release_guard.formal_receipts AS
 SELECT e.decision_id AS logical_id,(e.evidence#>>'{proof,source_id}')::uuid AS source_id,
   (e.evidence#>>'{proof,source_revision}')::bigint AS revision,e.execution,
   'registered'::text AS status,e.committed_at
 FROM release_guard.execution e WHERE e.evidence#>>'{proof,authority}'='guard_signed' AND e.action='qualification.register';
COMMIT;
