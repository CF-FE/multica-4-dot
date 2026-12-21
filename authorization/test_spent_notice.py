"""Render SQL for an empty disposable PostgreSQL database, never a service database."""
from hashlib import sha256
from pathlib import Path
from unittest import TestCase

SCOPE = "native_01a298a3479573dd9455ea88eabb5c2b"
OP = "9075a47b-e8cb-5e2b-9fbb-814edc1d72c2"
BOARD = "01a290b1-99ac-7d23-8792-e895d62f0053"
Q = "01a298ed-1ec4-71e1-8ec9-07d3c55cbf80"
A = "01a298ee-5ef6-78e1-ab04-35f17c7776bb"
X = "47a156ac9122cee1b3f59167e6fe7de6396832512b49859b0ca6d809cbc6eed2"
Y = "b72c7ac646216a89c6f04a98956a648cd9d62e8bb7c509404c36ee8c61d32fce"


def digest(text):
    return sha256(text.encode()).hexdigest()


def manifest(x=X,y=Y):
    return f"/note\n\nAUTHZ-SCOPE-CHECK/1 {SCOPE} {OP}\n3096 {Q} {x} condition\n3097 {A} {y} condition"


def fixture():
    source=Path(__file__).with_name("install.sql").read_text()
    fn=source[source.index("CREATE OR REPLACE FUNCTION release_guard.scope_clarified("):
              source.index("REVOKE ALL ON FUNCTION release_guard.scope_clarified")]
    x,y=map(digest,("询问用途及撤销","同意，撤销即停"))
    note=manifest(x,y)
    for a,b in [(X,x),(Y,y),(digest(manifest()),digest(note))]:
        assert fn.count(a)==1
        fn=fn.replace(a,b)
    w,lead,member,reviewer,r1,r2,n,r,extra=[f"00000000-0000-0000-0000-{i:012}" for i in range(1,10)]
    return f"""
BEGIN;
CREATE SCHEMA release_guard;
CREATE TABLE public.comment(id uuid,workspace_id uuid,issue_id uuid,parent_id uuid,author_type text,
 author_id uuid,source_task_id uuid,type text,content text,revision int,created_at timestamptz,
 updated_at timestamptz,deleted_at timestamptz);
CREATE TABLE public.agent(id uuid,workspace_id uuid,archived_at timestamptz);
CREATE TABLE public.agent_task_queue(id uuid,agent_id uuid,issue_id uuid,status text,started_at timestamptz,completed_at timestamptz);
SET LOCAL search_path=release_guard,public;
CREATE TABLE journal(scope text,seq bigint,comment_id uuid,event text,after_image jsonb);
CREATE TABLE origin(scope text,config jsonb,issue_id uuid,intact boolean,suspended boolean);
CREATE TABLE scope_manifest(scope text,manifest_sha text);
CREATE TABLE ticket(execution uuid,scope text,task_id uuid,used_at timestamptz);
CREATE TABLE execution(execution uuid,scope text,action text,purpose text);
CREATE TABLE writer_report(execution uuid,task_id uuid);
{fn}
INSERT INTO origin VALUES ('{SCOPE}','{{"auto_bound":true,"level":2,"adapter":"external_effect",
 "action":"artifact.freeze","purpose":"internal_script_freeze","max_uses":1,"executions":["{OP}"],
 "agent":"{lead}","approver":"{member}","reviewer":"{reviewer}","workspace":"{w}",
 "question":"{extra}","authorization_source":"{r1}","withdrawal":"撤销"}}','{BOARD}',true,false);
INSERT INTO scope_manifest VALUES ('{SCOPE}','unused-original');
INSERT INTO ticket VALUES ('{OP}','{SCOPE}','{extra}','2026-01-01');
INSERT INTO execution VALUES ('{OP}','{SCOPE}','artifact.freeze','internal_script_freeze');
INSERT INTO writer_report VALUES ('{OP}','{extra}');
INSERT INTO agent VALUES ('{reviewer}','{w}',NULL);
INSERT INTO agent_task_queue VALUES ('{r1}','{lead}','{BOARD}','completed','2026-01-02','2026-01-04'),
 ('{r2}','{reviewer}','{BOARD}','running','2026-01-06','2026-01-08');
INSERT INTO comment VALUES
 ('{Q}','{w}','{BOARD}',NULL,'agent','{lead}','{r1}','comment','询问用途及撤销',1,'2026-01-03','2026-01-03',NULL),
 ('{A}','{w}','{BOARD}','{Q}','member','{member}',NULL,'comment','同意，撤销即停',1,'2026-01-04','2026-01-04',NULL),
 ('{n}','{w}','{BOARD}',NULL,'member','{member}',NULL,'comment','{note}',1,'2026-01-05','2026-01-05',NULL),
 ('{r}','{w}','{BOARD}','{n}','agent','{reviewer}','{r2}','comment','/note

AUTHZ-SCOPE-REVIEW/1 {SCOPE} {n} {digest(note)}',1,'2026-01-07','2026-01-07',NULL),
 ('{extra}','{w}','{BOARD}',NULL,'member','{member}',NULL,'comment','撤销',1,'2026-01-09','2026-01-09',NULL);
INSERT INTO journal SELECT '{SCOPE}',3095+row_number() over(order by created_at),id,'INSERT',
 jsonb_build_object('signals',jsonb_build_array('all'),'sha',encode(sha256(convert_to(content,'UTF8')),'hex'),
 'source',source_task_id,'parent',parent_id,'author',author_id) FROM comment;
CREATE FUNCTION release_guard.expect(n int) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
 IF (SELECT count(*) FROM journal j WHERE scope_clarified(j))<>n
 OR EXISTS (SELECT FROM journal j WHERE seq>3097 AND scope_clarified(j))
 THEN RAISE EXCEPTION 'wrong number of cleared events, expected %',n; END IF;
END $$;
SELECT expect(0);
UPDATE agent_task_queue SET status='completed';
SELECT expect(2);
SAVEPOINT baseline;
UPDATE comment SET revision=2 WHERE id='{A}';
SELECT expect(0);
ROLLBACK TO baseline;
UPDATE comment SET content='撤销' WHERE id='{Q}';
SELECT expect(0);
ROLLBACK TO baseline;
UPDATE ticket SET used_at=NULL;
SELECT expect(0);
ROLLBACK TO baseline;
UPDATE comment SET author_id='{lead}' WHERE id='{r}';
SELECT expect(0);
ROLLBACK TO baseline;
UPDATE comment SET content=content||'x' WHERE id='{n}';
SELECT expect(0);
ROLLBACK TO baseline;
UPDATE journal SET after_image=after_image||'{{"stop_kind":"pause"}}' WHERE seq=3097;
SELECT expect(0);
ROLLBACK TO baseline;
DELETE FROM writer_report;
SELECT expect(0);
ROLLBACK TO baseline;
SELECT expect(2);
ROLLBACK;
"""


class SpentNotice(TestCase):
    def test_transaction_pins(self):
        self.assertIn("SELECT expect(2)",fixture())
        self.assertEqual(digest(manifest()),"73c9f64a65939db8b9e979ffd432fb789b4f0cda3dc6b4ea4eebf32f3b0c9c47")


if __name__=="__main__":
    print(fixture())
