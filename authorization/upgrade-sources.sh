#!/bin/bash
# One-time upgrade from eec3e88. Stop Guard, not the native Multica comment journal.
set -euo pipefail
cd /opt/multica-guard
test "$(id -u)" = 0
install -d -m700 /etc/multica-guard-evidence
if [ ! -e /etc/multica-guard-evidence/issuers.json ]; then
  printf '[]\n' >/etc/multica-guard-evidence/issuers.json
fi
chmod 700 evidence evidence/psql
test -f /opt/multica-guard/evidence/schema.sql
pg(){ docker exec -i multica-postgres-1 psql -XqAt -U multica -v ON_ERROR_STOP=1 "$@"; }
test "$(pg -c "SELECT to_regclass('release_guard.sources') IS NULL AND count(*)=1 AND bool_and(scope='fanren.p023' AND intact AND NOT suspended) FROM release_guard.origin")" = t
python3 -IB compatibility.py --live /opt/multica --installed
docker compose stop guard
test "$(pg -c "SELECT NOT EXISTS(SELECT FROM release_guard.ticket WHERE used_at IS NULL AND expires_at>clock_timestamp())")" = t
backup=$(mktemp -d /var/backups/guard-upgrade.XXXXXXXX)
echo "$backup"
docker exec multica-postgres-1 pg_dump -U multica -Fc multica >"$backup/before.dump"
docker exec -i multica-postgres-1 pg_restore -l <"$backup/before.dump" >/dev/null
cp -a code board-code "$backup/"
pg </opt/multica-guard/evidence/schema.sql
pg <sources.sql
{
 echo 'BEGIN; SET LOCAL ROLE release_guard_owner;'
 for fn in snapshot bind; do
  sed -n "/^CREATE FUNCTION release_guard.$fn(/,/^END \\$\\$;/p" install.sql | sed 's/^CREATE FUNCTION/CREATE OR REPLACE FUNCTION/'
 done
 echo 'COMMIT;'
} |pg
test "$(pg -c "SELECT count(*) FROM pg_proc WHERE pronamespace='release_guard'::regnamespace AND proname IN ('snapshot','bind') AND prosrc LIKE '%proof%'")" = 2
test "$(pg -c "SET ROLE release_guard_board;SELECT release_guard.source_info('fanren.p023')->>'authority'")" = multica
install -m644 authority.py reference.py native.py read_api.py fanren.py protocol.py bindings.json policy.py p023_representative_policy.py board.sql code/
install -m644 cloud_board.py protocol.py policy.py bindings.json board.sql board-code/
install -m644 board/index.html board-code/board/
docker compose up -d --no-build --pull never guard
docker compose restart board
python3 -IB compatibility.py --live /opt/multica --installed
