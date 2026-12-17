#!/bin/bash
# First installation only. Dedicated database login, keypair and mount for the Web container.
set -euo pipefail
umask 077
test "$(id -u)" = 0
private=/etc/multica-board
mkdir -m700 "$private"
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 \
  -subj /CN=multica-board -addext 'subjectAltName=IP:10.207.56.3' -addext 'basicConstraints=critical,CA:FALSE' \
  -addext 'extendedKeyUsage=serverAuth' -keyout "$private/key.pem" -out "$private/cert.pem"
password=$(openssl rand -hex 32)
printf 'postgres:5432:multica:release_guard_web:%s\n' "$password" >"$private/pgpass"
chmod 600 "$private/pgpass" "$private/key.pem"
chown -R 65531:65531 "$private"
pg(){ docker exec -i multica-postgres-1 psql -U multica -Xq -v ON_ERROR_STOP=1 "$@"; }
pg <<'SQL'
BEGIN;
CREATE ROLE release_guard_web LOGIN NOINHERIT CONNECTION LIMIT 4 PASSWORD NULL;
GRANT release_guard_board TO release_guard_web WITH INHERIT FALSE, SET TRUE;
ALTER ROLE release_guard_web SET default_transaction_read_only=on;
ALTER ROLE release_guard_web SET statement_timeout='4s';
COMMIT;
SQL
printf '%s\n%s\n' "$password" "$password" | pg -c '\password release_guard_web'
unset password
openssl x509 -in "$private/cert.pem" -noout -sha256 -fingerprint -enddate
