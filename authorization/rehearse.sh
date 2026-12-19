#!/bin/bash
# Root on Tencent. Every mutating command addresses a freshly created private shadow.
set -euo pipefail
umask 077
cd "$(dirname "$0")"
pg=multica-postgres-1
src=/opt/multica
db_image=$(docker inspect "$pg" -f '{{.Image}}')
api_image=${1:-$(docker inspect multica-backend-1 -f '{{.Image}}')}
stage=$(mktemp -d /var/backups/guard-shadow.XXXXXXXX)
suffix=${stage##*.}
db="guard-db-$suffix"
api="guard-api-$suffix"
net="guard-net-$suffix"
cleanup() {
    docker rm -fv "$api" "$db" >/dev/null 2>&1 || true
    docker network rm "$net" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker network create --internal "$net" >/dev/null
password=$(openssl rand -hex 32)
printf 'POSTGRES_USER=multica\nPOSTGRES_PASSWORD=%s\n' "$password" > "$stage/db.env"
printf 'DATABASE_URL=postgres://multica:%s@postgres:5432/multica?sslmode=disable\nJWT_SECRET=%s\nAPP_ENV=production\nPORT=8080\nFRONTEND_ORIGIN=http://127.0.0.1:3000\n' "$password" "$(openssl rand -hex 32)" > "$stage/api.env"
unset password
docker run --pull never --memory=400m -d --env-file "$stage/db.env" --network "$net" --network-alias postgres --name "$db" "$db_image" >/dev/null
for i in {1..40}; do if docker exec "$db" pg_isready -h 127.0.0.1 -U multica >/dev/null 2>&1; then break; fi; sleep 1; done
shadow(){ docker exec -i "$db" psql -U multica -d multica -XqAtw -v ON_ERROR_STOP=1 "$@"; }
echo "Isolated verification $stage"
docker exec "$pg" pg_dump -Fc -U multica multica > "$stage/source.dump"
# Role definitions are cluster-wide, outside pg_dump. Restore inert login substitutes.
docker exec -i "$db" pg_restore -l <"$stage/source.dump" >"$stage/toc"
if grep -q ' SCHEMA - release_guard ' "$stage/toc"; then
  shadow <<'SQL'
CREATE ROLE release_guard_owner NOLOGIN NOINHERIT;
CREATE ROLE release_guard_reader NOLOGIN NOINHERIT;
CREATE ROLE release_guard_board NOLOGIN;
CREATE ROLE release_guard_web NOLOGIN NOINHERIT;
CREATE ROLE multica_report_reader NOLOGIN;
CREATE ROLE multica_report_view_owner NOLOGIN;
GRANT release_guard_board TO release_guard_reader,release_guard_web WITH INHERIT FALSE, SET TRUE;
SQL
  docker exec -i "$db" pg_restore --exit-on-error -U multica -d multica <"$stage/source.dump"
  test "$(shadow -c 'SELECT bool_and(trigger_identity<>release_guard.trigger_identity() OR boot<>pg_postmaster_start_time()) FROM release_guard.origin')" = t
  echo "Installed database restored with invalidated continuity. No automatic activation."
else
  docker exec -i "$db" pg_restore --exit-on-error -U multica -d multica --no-owner --no-privileges < "$stage/source.dump"
  shadow -v bindings="$(cat code/bindings.json)" <install.sql
  shadow <board_access.sql
  shadow -v readers="$(cat code/readers.json)" <read_api.sql
  shadow <reference.sql
  shadow </opt/multica-guard/evidence/schema.sql
  shadow <sources.sql
  shadow <effect.sql
  shadow <context.sql
  shadow <native_answer.sql
  shadow <native_sources.sql
  shadow <delegation.sql
  shadow <delegation_read.sql
  shadow <internal_signoff.sql
fi
test "$(shadow -c "SELECT NOT has_table_privilege('release_guard_reader','release_guard.attestation','INSERT') AND NOT has_table_privilege('release_guard_board','release_guard.ticket','SELECT') AND has_function_privilege('release_guard_reader','release_guard.bind(text,uuid,text,uuid[],text,uuid,text,uuid)','EXECUTE')")" = t
# For the current image only, recreate the exact state before the last reversible index migration.
if [[ ${2:-} == rehearsal-831 ]]; then
 test "$(shadow -c "select count(*) from schema_migrations where version='831_cli_login_code_consumed_idx'")" = 1
 shadow < "$src/server/migrations/831_cli_login_code_consumed_idx.down.sql"
 shadow -c "DELETE FROM schema_migrations WHERE version='831_cli_login_code_consumed_idx'"
fi
shadow <audit.sql
shadow <<'SQL'
DO $$
DECLARE src public.comment; cfg jsonb;
BEGIN
 SELECT config INTO cfg FROM release_guard.origin WHERE config->>'adapter'='business_qualification' LIMIT 1;
 IF cfg IS NULL THEN RETURN; END IF;
 SELECT * INTO STRICT src FROM public.comment WHERE id=(SELECT jsonb_object_keys(cfg->'anchors') LIMIT 1)::uuid;
 src.content:='我撤回对 P023 代表轮的采用';
 IF release_guard.image(src,cfg)->>'signals' IS DISTINCT FROM '["all"]' THEN RAISE EXCEPTION 'baseline withdrawal'; END IF;
 src.content:='我不撤回对 P023 代表轮的采用';
 IF release_guard.image(src,cfg)->>'signals' IS NOT NULL THEN RAISE EXCEPTION 'negation'; END IF;
END $$;
SQL
shadow <suspend.sql
docker exec "$db" pg_dump -U multica -Fc multica > "$stage/with-guard.dump"
docker exec "$db" createdb -U multica restored
docker exec -i "$db" pg_restore --exit-on-error -U multica -d restored <"$stage/with-guard.dump"
docker exec -i "$db" psql -U multica -XqAt -d restored -v ON_ERROR_STOP=1 <audit.sql
test "$(docker exec "$db" psql -U multica -XAt -d restored -c 'SELECT bool_and(suspended AND trigger_identity<>release_guard.trigger_identity()) FROM release_guard.origin')" = t
echo "Restored copy closed, role grants retained"
before=$(shadow -c 'SELECT count(*) FROM schema_migrations')
docker run -d --pull never --memory=300m --network "$net" --name "$api" --env-file "$stage/api.env" "$api_image" >/dev/null
for i in {1..90}; do
 if docker exec "$api" wget -qO- http://127.0.0.1:8080/readyz 2>/dev/null | python3 -c 'import json,sys;d=json.load(sys.stdin);assert d["status"]=="ok" and all(d["checks"][k]=="ok" for k in ("db","migrations"))' 2>/dev/null; then break;fi
 sleep 1
done
docker exec "$api" wget -qO- http://127.0.0.1:8080/readyz
docker stop "$api" >/dev/null
echo "Migrations $before -> $(shadow -c 'SELECT count(*) FROM schema_migrations')"
if [[ ${2:-} == rehearsal-831 ]]; then
 test "$(shadow -c "select count(*) from schema_migrations where version='831_cli_login_code_consumed_idx'")" = 1
fi
# Changes on this copy only. Update an old post, restore its body, add and hard-delete a reply.
shadow <<'SQL'
BEGIN;
DO $$
DECLARE src public.comment; tmp uuid:=gen_random_uuid(); n bigint; origin_row release_guard.origin;
BEGIN
 SELECT * INTO STRICT origin_row FROM release_guard.origin ORDER BY scope LIMIT 1;
 SELECT * INTO STRICT src FROM public.comment WHERE issue_id=origin_row.issue_id AND deleted_at IS NULL ORDER BY created_at LIMIT 1;
 SELECT count(*) INTO n FROM release_guard.journal WHERE scope=origin_row.scope;
 UPDATE public.comment SET content='shadow edit',revision=revision+1 WHERE id=src.id;
 UPDATE public.comment SET content=src.content,revision=revision+1 WHERE id=src.id;
 INSERT INTO public.comment(id,issue_id,workspace_id,parent_id,author_type,author_id,content)
 VALUES(tmp,src.issue_id,src.workspace_id,src.id,src.author_type,src.author_id,'shadow reply');
 DELETE FROM public.comment WHERE id=tmp;
 IF (SELECT count(*) FROM release_guard.journal WHERE scope=origin_row.scope)<>n+4 THEN RAISE EXCEPTION 'journal gap';END IF;
END $$;
COMMIT;
SQL
shadow <audit.sql
if [[ ${2:-} == rehearsal-831 ]] && [[ $(shadow -c "select bool_and(trigger_identity=release_guard.trigger_identity()) from release_guard.origin") == t ]]; then
 shadow <resume.sql
 python3 compatibility.py --live "$src" --installed --container "$db"
fi
echo 'Isolated migration and mutation checks completed. No production change.'
