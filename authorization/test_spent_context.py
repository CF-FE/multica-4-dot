"""Render to a disposable PostgreSQL database only. Existing-schema collisions abort."""
from pathlib import Path
from unittest import TestCase

from test_spent_notice import fixture as base_fixture, OP, SCOPE, Q, A, digest
from upgrade_notice import register_spent

MEMBER = "00000000-0000-0000-0000-000000000007"
REVIEW = "00000000-0000-0000-0000-000000000008"


def note(x,y):
    return (f"/note\n\nAUTHZ-SPENT-CHECK/1 {SCOPE} {OP}\n3096 {Q} {digest(x)} context"
            f"\n3097 {A} {digest(y)} context")


def fixture(extra=""):
    source=Path(__file__).with_name("install.sql").read_text()
    fn=source[source.index("CREATE TABLE IF NOT EXISTS release_guard.spent_context"):
              source.index("-- Keep every raw signal.")]
    setup=base_fixture().split("INSERT INTO journal SELECT")[0]
    x="说明；撤回额外权属文书门槛未撤销声线采用。"+extra
    y="核对，撤回的是额外文书要求，继续。"
    n=note(x,y)
    sql=register_spent(n.encode(),MEMBER,REVIEW)
    registration=sql[sql.index("DO $register$"):sql.index("COMMIT;")]
    rendered=setup+f"""
ALTER TABLE journal ADD PRIMARY KEY(seq);
INSERT INTO agent SELECT author_id,workspace_id,NULL FROM comment WHERE id='{Q}';
ALTER TABLE writer_report ADD COLUMN reported_at timestamptz DEFAULT '2026-01-01';
ALTER TABLE execution ADD COLUMN actor jsonb;
ALTER TABLE execution ADD COLUMN candidate text DEFAULT 'test';
ALTER TABLE execution ADD COLUMN decision_id text DEFAULT 'd';
ALTER TABLE ticket ADD COLUMN decision_id text DEFAULT 'd';
CREATE TABLE fault(issue_id uuid);
UPDATE origin SET config=config||'{{"stop":["AUTHZ-STOP/1"],"targeted":[],"candidate":"test","withdrawal":"撤回|撤销|取消"}}';
UPDATE execution SET actor=jsonb_build_object('task',ticket.task_id,'agent',origin.config->>'agent') FROM ticket,origin;
CREATE FUNCTION release_guard.native_authority(jsonb) RETURNS boolean LANGUAGE sql AS $$ SELECT true $$;
{fn}
CREATE FUNCTION release_guard.signal_pending(j journal) RETURNS boolean LANGUAGE sql AS $$
 SELECT NOT release_guard.spent_clarified(j)
$$;
UPDATE comment SET content='{x}', parent_id='{MEMBER}' WHERE id='{Q}';
UPDATE comment SET content='{y}',author_id=(SELECT author_id FROM comment WHERE id='{Q}'),author_type='agent',
source_task_id=(SELECT source_task_id FROM comment WHERE id='{Q}') WHERE id='{A}';
UPDATE comment SET content='{n}' WHERE id='{MEMBER}';
UPDATE comment SET content='/note

AUTHZ-SPENT-REVIEW/1 {SCOPE} {MEMBER} {digest(n)}' WHERE id='{REVIEW}';
INSERT INTO journal SELECT '{SCOPE}',3095+row_number() over(order by created_at),id,'INSERT',
 jsonb_build_object('signals',jsonb_build_array('all'),'sha',encode(sha256(convert_to(content,'UTF8')),'hex'),
 'source',source_task_id,'parent',parent_id,'author',author_id) FROM comment;
CREATE FUNCTION release_guard.expect(n int) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF (SELECT count(*) FROM journal j WHERE spent_clarified(j))<>n
 OR EXISTS (SELECT FROM journal j WHERE seq>3097 AND spent_clarified(j))
 THEN RAISE EXCEPTION 'wrong cleared events, expected %',n; END IF;
END $$;
SELECT expect(0);
UPDATE agent_task_queue SET status='completed';
{registration}
SELECT expect(2);
{registration}
SELECT expect(2);
SAVEPOINT clean;
UPDATE comment SET revision=2 WHERE id='{Q}';
SELECT expect(0);
ROLLBACK TO clean;
UPDATE agent_task_queue SET status='running';
SELECT expect(0);
ROLLBACK TO clean;
DELETE FROM writer_report;
SELECT expect(0);
ROLLBACK TO clean;
UPDATE journal SET after_image=after_image||'{{"stop_kind":"explicit"}}' WHERE seq=3096;
SELECT expect(0);
ROLLBACK TO clean;
UPDATE comment SET content='取消本次' WHERE id='{A}';
SELECT expect(0);
ROLLBACK;
"""


    if extra:
        pos=rendered.index(registration)
        wrapped=registration[registration.index("DECLARE"):registration.rindex("END $register$;")]
        # Return an error if the administrator could register either half of this batch.
        return rendered[:pos]+f"""
DO $bad$
BEGIN
 {wrapped}
 END;
 RAISE EXCEPTION 'unexpected registration';
EXCEPTION WHEN raise_exception THEN
 IF SQLERRM<>'unverified spent context' THEN RAISE; END IF;
END $bad$;
SELECT expect(0);
ROLLBACK;
"""
    return rendered


class SpentBatch(TestCase):
    def test_protocol(self):
        body=note("a","b")
        for bad in (body+"\n",body.replace("3097","3096"),body.replace("context","other"),
                    body.replace(A,Q),body.replace("3096","3096;")):
            with self.assertRaises(ValueError):
                register_spent(bad.encode(),MEMBER,REVIEW)
        self.assertIn("spent_clarified",fixture())


if __name__=="__main__":
    print(fixture())
    for clause in ("暂停。","停止！","先停操作","取消本次，其他照旧","AUTHZ-STOP/1","\nVOICE-STOP/1 test"):
        print(fixture(clause))
