#!/bin/bash
# Root-only key for committed execution receipts. Never an issuer for business grants.
set -euo pipefail
umask 077
test "$(id -u)" = 0
cd /etc/multica-guard
if [ ! -e dispatch.key ] && [ ! -e dispatch.cer ]; then
  openssl req -new -x509 -nodes -newkey rsa:3072 -days 365 -sha256 -subj /CN=guard-dispatch \
    -addext basicConstraints=critical,CA:FALSE -addext keyUsage=critical,digitalSignature \
    -outform DER -out dispatch.cer -keyout dispatch.key 2>/dev/null
fi
cmp <(openssl x509 -inform DER -in dispatch.cer -pubkey -noout) <(openssl pkey -in dispatch.key -pubout)
chmod 600 dispatch.key
chown 65532:65532 dispatch.key
chmod 644 dispatch.cer
openssl x509 -inform DER -in dispatch.cer -checkend 86400 -noout
