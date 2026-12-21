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


def register_spent(raw, member, review):
    """Generate a separate append-only transaction, without DDL or approval writes."""
    if str(UUID(member))!=member or str(UUID(review))!=review or member==review:
        raise ValueError("invalid dual review")
    lines=raw.decode("ascii").split("\n")
    if lines[:2]!=["/note",""] or not 4<=len(lines)<=67:
        raise ValueError("expected 1..64 events")
    tag,scope,execution=lines[2].split(" ")
    if (tag!="AUTHZ-SPENT-CHECK/1" or not re.fullmatch("native_[0-9a-f]{32}",scope)
            or str(UUID(execution))!=execution):
        raise ValueError("wrong spent review header")
    last=0
    keys=[]
    seen=set()
    for line in lines[3:]:
        seq,key,sha,label=line.split(" ")
        if (not re.fullmatch("[1-9][0-9]{0,17}",seq) or int(seq)<=last or key in seen
                or str(UUID(key))!=key or not re.fullmatch("[0-9a-f]{64}",sha) or label!="context"):
            raise ValueError("invalid spent context")
        keys.append(seq)
        last=int(seq)
        seen.add(key)
    pin=sha256(raw).hexdigest()
    return f"""\set ON_ERROR_STOP on
BEGIN;
SET LOCAL ROLE release_guard_owner;
SET LOCAL lock_timeout='1500ms';
SET LOCAL statement_timeout='25s';
SET LOCAL jit=off;
LOCK TABLE release_guard.origin,release_guard.ticket,release_guard.spent_context IN SHARE ROW EXCLUSIVE MODE;
DO $register$
DECLARE
 want bigint[]:=ARRAY[{','.join(keys)}]::bigint[];
 k text:='{scope}';
 original boolean;
BEGIN
 SELECT EXISTS(SELECT FROM release_guard.spent_context WHERE scope=k AND seq=ANY(want)) INTO original;
 IF original THEN
   IF (SELECT count(*) FROM release_guard.spent_context WHERE scope=k AND seq=ANY(want)
       AND execution='{execution}' AND pin='{pin}' AND member_note='{member}' AND review_note='{review}')<>cardinality(want)
   THEN RAISE EXCEPTION 'different evidence or overlapping batch'; END IF;
 ELSE
   IF (SELECT count(*) FROM release_guard.journal j WHERE j.scope=k AND j.seq=ANY(want)
         AND release_guard.signal_pending(j))<>cardinality(want)
   THEN RAISE EXCEPTION 'not a current pending batch'; END IF;
   INSERT INTO release_guard.spent_context(scope,execution,seq,pin,member_note,review_note)
     SELECT k,'{execution}',n,'{pin}','{member}','{review}' FROM unnest(want) n;
 END IF;
 IF (SELECT count(*) FROM release_guard.journal j WHERE j.scope=k AND j.seq=ANY(want)
     AND release_guard.spent_clarified(j) AND NOT release_guard.signal_pending(j))<>cardinality(want)
 THEN RAISE EXCEPTION 'unverified spent context'; END IF;
END $register$;
COMMIT;
"""


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reviewed-note",type=Path)
    parser.add_argument("--spent-note",type=Path)
    parser.add_argument("--member-note-id")
    parser.add_argument("--review-note-id")
    args=parser.parse_args()
    if args.spent_note or args.member_note_id or args.review_note_id:
        if args.reviewed_note or not all((args.spent_note,args.member_note_id,args.review_note_id)):
            parser.error("spent review requires its own note and both native IDs")
        print(register_spent(args.spent_note.read_bytes(),args.member_note_id,args.review_note_id))
        raise SystemExit
    body=args.reviewed_note.read_bytes() if args.reviewed_note else b""
    if args.reviewed_note and not body:
        parser.error("empty reviewed note")
    print(migration(Path(__file__).with_name("install.sql").read_text(),body))
