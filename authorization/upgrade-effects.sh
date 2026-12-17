#!/bin/bash
# Upgrade an existing single-source installation. Keep old writers stopped on error.
set -euo pipefail
umask 077
test "$(id -u)" = 0
cd /opt/multica-guard
pg(){ docker exec -i multica-postgres-1 psql -XqAt -U multica -v ON_ERROR_STOP=1 "$@"; }
python3 -IB compatibility.py --live /opt/multica --installed
test "$(pg -c "SELECT count(*)>0 AND bool_and(intact AND NOT suspended) FROM release_guard.origin")" = t
test -s readers.json
test -s business_qualification.py
pg -c "SELECT json_agg(config ORDER BY scope) FROM release_guard.origin" | python3 -c '
import json,sys
old=json.load(sys.stdin)
new=sorted(json.load(open("bindings.json")),key=lambda c:c["id"])
for c in old:
    if c["adapter"]=="p023":
        c["adapter"]="business_qualification"
        c["mirror_source"],=[k for k,v in c["anchors"].items() if v[0]=="member"]
if old!=new:raise SystemExit("unaudited binding change")'
docker compose stop guard board
test "$(pg -c "SELECT NOT EXISTS(SELECT FROM release_guard.ticket WHERE used_at IS NULL AND expires_at>clock_timestamp())")" = t
backup=$(mktemp -d /var/backups/guard-writers.XXXXXXXX)
echo "$backup"
docker exec multica-postgres-1 pg_dump -U multica -Fc multica >"$backup/before.dump"
docker exec -i multica-postgres-1 pg_restore -l <"$backup/before.dump" >/dev/null
cp -a code board-code "$backup/"
bash setup-dispatch.sh
pg -v readers="$(cat readers.json)" <read_api.sql
pg <context.sql
sed 's/^CREATE FUNCTION/CREATE OR REPLACE FUNCTION/' reference.sql |pg
pg <evidence/schema.sql
pg -v bindings="$(cat bindings.json)" <<'SQL'
BEGIN;
SET LOCAL lock_timeout='2s';
LOCK TABLE public.comment IN SHARE ROW EXCLUSIVE MODE;
UPDATE release_guard.origin o SET config=v, epoch=gen_random_uuid(), challenge=gen_random_uuid()
 FROM jsonb_array_elements(:'bindings'::jsonb) v WHERE o.scope=v->>'id';
COMMIT;
SQL
pg <effect.sql
{
 echo 'BEGIN; SET LOCAL ROLE release_guard_owner;'
 for fn in receipt bind; do
  sed -n "/^CREATE FUNCTION release_guard.$fn(/,/^END \\$\\$;/p" install.sql | sed 's/^CREATE FUNCTION/CREATE OR REPLACE FUNCTION/'
 done
 sed -n '/^CREATE VIEW release_guard.formal_receipts AS/,/^ FROM release_guard.execution /p' sources.sql | sed 's/^CREATE VIEW/CREATE OR REPLACE VIEW/'
 echo 'COMMIT;'
} |pg
test "$(pg -c "SELECT count(*) FROM pg_proc WHERE pronamespace='release_guard'::regnamespace AND proname IN ('receipt','bind','report') AND prosrc LIKE '%external_effect%'")" = 3
install -m644 authority.py reference.py native.py read_api.py protocol.py bindings.json readers.json policy.py business_qualification.py p023_representative_policy.py board.sql code/
if test -f code/fanren.py; then mv code/fanren.py "$backup/retired-adapter.py";fi
install -m644 coverage.json board.sql cloud_board.py policy.py protocol.py readers.json bindings.json board-code/
install -m644 board/index.html board-code/board/
docker compose up -d --no-build --pull never guard
docker compose up -d --no-build --pull never board
python3 -IB compatibility.py --live /opt/multica --installed
