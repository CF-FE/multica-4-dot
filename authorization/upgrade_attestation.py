"""Emit the attestation upgrade for a stopped Guard. Reuse the clean-install definitions."""
from pathlib import Path


def migration(source):
    yield """BEGIN;
SET LOCAL lock_timeout='2s';
SET LOCAL statement_timeout='15s';
SET LOCAL ROLE release_guard_owner;
LOCK TABLE release_guard.origin,release_guard.ticket,release_guard.attestation IN SHARE ROW EXCLUSIVE MODE;
DO $check$
BEGIN
 IF EXISTS(SELECT FROM release_guard.ticket WHERE used_at IS NULL AND expires_at>clock_timestamp())
 OR NOT EXISTS(SELECT FROM pg_constraint WHERE conrelid='release_guard.attestation'::regclass
   AND contype='p' AND pg_get_constraintdef(oid)='PRIMARY KEY (scope, epoch, challenge, changes, refs)')
 THEN RAISE EXCEPTION 'unsettled ticket or unexpected attestation key'; END IF;
END $check$;
ALTER TABLE release_guard.attestation DROP CONSTRAINT IF EXISTS attestation_evidence_id_key;"""
    for name in ("snapshot", "receipt", "bind"):
        first = source.index("CREATE FUNCTION release_guard." + name + "(")
        last = source.index("END $$;", first) + len("END $$;")
        yield source[first:last].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    yield "COMMIT;"


if __name__ == "__main__":
    print("\n".join(migration(Path(__file__).with_name("install.sql").read_text())))
