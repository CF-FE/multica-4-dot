#!/bin/bash
# First installation on the authorized Tencent host only. Never print secret material.
set -euo pipefail
umask 077
cd /opt/multica-guard
test "$(id -u)" = 0
python3 compatibility.py --live /opt/multica
install -d -m700 /etc/multica-guard-evidence
if [ ! -e /etc/multica-guard-evidence/issuers.json ]; then
  printf '[]\n' >/etc/multica-guard-evidence/issuers.json
fi
chmod 700 evidence evidence/psql
pg=multica-postgres-1
test "$(docker inspect multica-run-reader-reader-1 -f '{{.Image}}')" = "$(docker image inspect multica-runtime:pg17 -f '{{.Id}}')"
docker compose config -q
test -s /opt/multica-guard/evidence/schema.sql
mkdir -m 700 /etc/multica-guard
private=/etc/multica-guard
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 \
  -subj /CN=multica-guard -addext 'subjectAltName=IP:10.207.56.3' -addext 'basicConstraints=critical,CA:FALSE' \
  -addext 'extendedKeyUsage=serverAuth' -keyout "$private/key.pem" -out "$private/cert.pem"
chmod 644 "$private/cert.pem"
openssl rand -hex 32 >"$private/reference.key"
password=$(openssl rand -hex 32)
printf 'postgres:5432:multica:release_guard_reader:%s\n' "$password" >"$private/pgpass"
chmod 600 "$private/pgpass" "$private/key.pem"
chown -R 65532:65532 "$private"
backup=$(mktemp -d /var/backups/multica-guard.XXXXXXXX)
echo "Backup $backup"
docker exec "$pg" pg_dump -U multica -Fc multica >"$backup/before.dump"
docker exec -i "$pg" pg_restore -l <"$backup/before.dump" >/dev/null
docker exec -i "$pg" psql -U multica -Xq -v ON_ERROR_STOP=1 </opt/multica-guard/evidence/schema.sql
# No login secret until the schema transaction succeeds. psql generates the SCRAM verifier.
docker exec -i "$pg" psql -U multica -Xq -v bindings="$(cat code/bindings.json)" -v ON_ERROR_STOP=1 <install.sql
printf '%s\n%s\n' "$password" "$password" | docker exec -i "$pg" psql -U multica -Xq -v ON_ERROR_STOP=1 -c '\password release_guard_reader'
unset password
for sql in board_access.sql read_api.sql reference.sql sources.sql effect.sql context.sql native_answer.sql native_sources.sql reply_stop.sql delegation.sql delegation_read.sql internal_signoff.sql; do
  docker exec -i "$pg" psql -U multica -Xq -v ON_ERROR_STOP=1 -v readers="$(cat code/readers.json)" <"$sql"
done
bash setup-dispatch.sh
docker compose up -d --no-build --pull never guard
