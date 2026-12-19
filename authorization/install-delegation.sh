#!/bin/bash
# One-time transition from the opaque-ID installation. No identity or permission enrollment.
set -euo pipefail
umask 077
test "$(id -u)" = 0
cd /opt/multica-guard
pg(){ docker exec -i multica-postgres-1 psql -XqAt -U multica -v ON_ERROR_STOP=1 "$@"; }
test ! -e /etc/multica-guard/delegates.json
test "$(pg -c "SELECT to_regclass('release_guard.delegation') IS NULL")" = t
# This legacy installer must fail before any downtime on an older schema.
test "$(pg -c "SELECT to_regprocedure('release_guard.native_answer(text,text,text)') IS NOT NULL AND
 to_regclass('guard_evidence.native_workspace') IS NOT NULL AND
 to_regprocedure('release_guard.extra_identity(uuid)') IS NOT NULL AND
 EXISTS(SELECT FROM pg_attribute WHERE attrelid='public.project_member'::regclass AND attname='added_by' AND NOT attisdropped)")" = t || {
 echo 'Missing native source functions or project membership schema. Stop before cutover.' >&2
 exit 1
}
python3 -IB compatibility.py --live /opt/multica --installed
backup=$(mktemp -d /var/backups/guard-delegation.XXXXXXXX)
echo "$backup"
cp -a code board-code "$backup/"
docker exec multica-postgres-1 pg_dump -U multica -Fc multica >"$backup/state.dump"
docker exec -i multica-postgres-1 pg_restore -l <"$backup/state.dump" >"$backup/toc"
test "$(pg -c "SELECT count(*) FROM agent_task_queue WHERE status='running'")" = 0
docker compose stop guard board
test "$(pg -c "SELECT count(*) FROM release_guard.ticket WHERE used_at IS NULL AND expires_at>clock_timestamp()")" = 0
{
 sed '$d' delegation.sql
 sed -n '/^CREATE FUNCTION release_guard.bind(/,/^END \$\$;/p' install.sql | sed 's/^CREATE FUNCTION/CREATE OR REPLACE FUNCTION/'
 echo 'COMMIT;'
} >"$backup/apply.sql"
grep -q 'CREATE OR REPLACE FUNCTION release_guard.bind(' "$backup/apply.sql"
pg <"$backup/apply.sql"
test "$(pg -c "SELECT count(*) FROM pg_proc WHERE pronamespace='release_guard'::regnamespace AND proname='bind' AND prosrc LIKE '%guard_delegated_ticket%'")" = 1
install -m644 authority.py protocol.py delegated.py code/
install -m644 cloud_board.py protocol.py board-code/
install -m644 board/index.html board-code/board/
docker compose start guard board
python3 -IB compatibility.py --live /opt/multica --installed
