"""Emit the two notice functions from install.sql, without replaying enrollment."""
from pathlib import Path


def migration(source):
    start = source.index("CREATE OR REPLACE FUNCTION release_guard.notice_clarified(")
    end = source.index("CREATE FUNCTION release_guard.trigger_identity()", start)
    return r"""\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='1500ms';
SET LOCAL statement_timeout='15s';
SET LOCAL ROLE release_guard_owner;
LOCK TABLE release_guard.origin,release_guard.ticket IN SHARE ROW EXCLUSIVE MODE;
DO $check$
BEGIN
 IF EXISTS(SELECT FROM release_guard.ticket WHERE used_at IS NULL AND expires_at>clock_timestamp())
 THEN RAISE EXCEPTION 'pending tickets'; END IF;
END $check$;
CREATE TEMP TABLE notice_before ON COMMIT DROP AS
 SELECT j.seq, release_guard.signal_pending(j) AS pending FROM release_guard.journal j
 WHERE j.after_image->>'signals' IS NOT NULL;
""" + source[start:end] + """
DO $check$
BEGIN
 IF EXISTS(SELECT FROM notice_before b JOIN release_guard.journal j USING(seq)
           WHERE b.pending IS DISTINCT FROM release_guard.signal_pending(j))
 THEN RAISE EXCEPTION 'unexpected change to a recorded signal'; END IF;
END $check$;
COMMIT;
"""


if __name__ == "__main__":
    print(migration(Path(__file__).with_name("install.sql").read_text()))
