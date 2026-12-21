"""Update clarification predicates without replaying enrollment or altering old decisions."""
from pathlib import Path
from hashlib import sha256
import argparse
import re
from uuid import UUID


def pin_reviewed(raw):
    """Pin the exact operator-reviewed body. Never derive an allow-list from pending signals."""
    lines = raw.decode("ascii").split("\n")
    if lines[:2] != ["/note",""] or not 4 <= len(lines) <= 67:
        raise ValueError("expected a full member note containing 1..64 events")
    tag,scope,execution = lines[2].split(" ")
    if (tag != "AUTHZ-SCOPE-CHECK/1" or not re.fullmatch("native_[0-9a-f]{32}",scope)
            or str(UUID(execution)) != execution):
        raise ValueError("wrong review header")
    selected=[]
    seen=set()
    last=0
    for row in lines[3:]:
        number,comment,digest,label=row.split(" ")
        if (not re.fullmatch("[1-9][0-9]{0,17}",number) or int(number)<=last
                or str(UUID(comment))!=comment or comment in seen or not re.fullmatch("[a-f0-9]{64}",digest)
                or label not in ("condition","other")):
            raise ValueError("invalid review entry")
        seen.add(comment)
        last=int(number)
        selected.append(f"({number}::bigint,'{comment}'::uuid,'{digest}')")
    pin=sha256(raw).hexdigest()
    return f"""
DO $manifest$
BEGIN
 IF NOT EXISTS(SELECT FROM release_guard.origin o WHERE o.scope='{scope}'
    AND o.config->>'action'='artifact.freeze' AND o.config->>'purpose'='internal_script_freeze'
    AND o.config->'executions'='["{execution}"]'::jsonb AND o.intact AND NOT o.suspended)
   OR EXISTS(SELECT FROM release_guard.ticket WHERE scope='{scope}' AND used_at IS NOT NULL)
   OR EXISTS(SELECT FROM (VALUES {','.join(selected)}) v(seq,id,sha)
      WHERE NOT EXISTS(SELECT FROM release_guard.journal j WHERE j.seq=v.seq AND j.scope='{scope}'
        AND j.comment_id=v.id AND j.after_image->>'sha'=v.sha AND j.event IN ('INSERT','baseline')
        AND j.after_image->'signals'='["all"]'::jsonb AND NOT j.after_image ? 'stop_kind'
        AND release_guard.signal_pending(j)))
 THEN RAISE EXCEPTION 'scope or selected evidence changed'; END IF;
 INSERT INTO release_guard.scope_manifest VALUES ('{scope}','{pin}');
END $manifest$;
"""


def migration(source, manifest=b""):
    start = source.index("CREATE OR REPLACE FUNCTION release_guard.notice_clarified(")
    end = source.index("CREATE FUNCTION release_guard.trigger_identity()", start)
    return r"""\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='1500ms';
SET LOCAL statement_timeout='15s';
SET LOCAL jit=off;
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
""" + source[start:end] + (pin_reviewed(manifest) if manifest else "") + """
DO $check$
BEGIN
 IF EXISTS(SELECT FROM notice_before b JOIN release_guard.journal j USING(seq)
           WHERE b.pending IS DISTINCT FROM release_guard.signal_pending(j))
 THEN RAISE EXCEPTION 'unexpected change to a recorded signal'; END IF;
END $check$;
COMMIT;
"""


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed-note",type=Path)
    args=parser.parse_args()
    body=args.reviewed_note.read_bytes() if args.reviewed_note else b""
    if args.reviewed_note and not body:
        parser.error("empty reviewed note")
    print(migration(Path(__file__).with_name("install.sql").read_text(),body))
