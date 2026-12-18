#!/bin/bash
cd "$(dirname "$0")" || exit 1
set -euo pipefail
name=clou170-pgcheck-61217
id=$(docker run --network none --pull never --name "$name" --memory 400m --tmpfs /var/lib/postgresql/data -d -e POSTGRES_USER=multica -e POSTGRES_HOST_AUTH_METHOD=trust "$PG_IMAGE")
trap 'docker rm -fv "$id" >/dev/null' EXIT
for i in {1..45}; do docker exec "$id" pg_isready -h 127.0.0.1 -U multica && break; sleep 1; done
docker exec "$id" createdb -U multica effects
bindings=$(python3 -IB test_effects.py bindings)
(sed "s/<> 'synthetic'/<> 'effects'/" fixture.sql;python3 -IB test_effects.py seed;cat install.sql reference.sql evidence/schema.sql board_access.sql read_api.sql sources.sql effect.sql context.sql native_answer.sql native_sources.sql reply_stop.sql delegation.sql) | docker exec -i "$id" psql -XqAt -v ON_ERROR_STOP=1 -U multica -v readers='[]' -v bindings="$bindings" -d effects
GUARD_SYNTHETIC=1 python3 -IB test_effects.py -v
