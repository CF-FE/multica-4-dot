#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
id=$(docker run --network none --pull never --name guard-native-test --memory 400m --tmpfs /var/lib/postgresql/data -d -e POSTGRES_USER=multica -e POSTGRES_HOST_AUTH_METHOD=trust "$PG_IMAGE")
trap 'docker rm -fv "$id" >/dev/null' EXIT
for i in {1..45}; do docker exec "$id" pg_isready -h 127.0.0.1 -U multica && break; sleep 1; done
docker exec "$id" createdb -U multica synthetic
bindings=$(python3 -B -c 'import test_guard,json; print(json.dumps(test_guard.synthetic_rules()))')
(cat fixture.sql
 echo 'ALTER TABLE public.comment ADD COLUMN IF NOT EXISTS actor_source text;'
 cat install.sql reference.sql evidence/schema.sql board_access.sql read_api.sql sources.sql effect.sql context.sql native_answer.sql native_sources.sql reply_stop.sql test_native_answer.sql) |
 docker exec -i "$id" psql -XqAt -v ON_ERROR_STOP=1 -U multica -v readers='[]' -v bindings="$bindings" -d synthetic
for pass in 1 2;do
 python3 -IB upgrade_sources.py |docker exec -i "$id" psql -XqAt -v ON_ERROR_STOP=1 -U multica -d synthetic
done
GUARD_SYNTHETIC=1 python3 -IB test_http.py -v
