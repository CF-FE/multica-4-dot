"""Integration of real signatures and PostgreSQL with disposable local effects."""
import os
from pathlib import Path
import json
import sys
import unittest
import tempfile
import subprocess
from unittest.mock import patch
from uuid import uuid5, NAMESPACE_URL

sys.path.insert(0,str(Path(__file__).resolve().parent))
import guard_writer as writer
import delegated
from test_guard import synthetic_rules, synthetic_rules_confirmation, p, protocol, a
from signed_fixture import ds, statement

ACTIONS = ("sample.adopt","recording.claim","recording.produce","recording.batch","recording.rework",
           "recording.reuse","cover.claim","cover.produce","cover.adopt","episode.accept","media.publish")
TASK = "99999999-9999-4999-8999-999999999999"
REVIEW_TASK = "88888888-8888-4888-8888-888888888888"
SUBJECT = dict(operation_id="test-order", resource="fixture-01", version="frozen-v1")


def identity(value):
    return str(uuid5(NAMESPACE_URL, "isolated-test/"+value))


def fixtures():
    for action in ACTIONS:
        confirmation = dict(synthetic_rules_confirmation(), reply_id="fixture-"+action)
        ids = sorted(writer.operation(action,dict(SUBJECT,resource=resource),p.PROJECT)
                     for resource in ("fixture-01","fixture-02"))
        cfg = dict(synthetic_rules()[1], id="test."+action, action=action, adapter="external_effect",
                   project=p.PROJECT, candidate=p.digest(protocol.encode(ids)), executions=ids,
                   decision_id="test-"+action, level=protocol.policy.ACTIONS[action].level)
        doc = dict(logical_id=cfg["decision_id"], source_id=identity(action), revision=1,
                   state="active", payload={k:cfg[k] for k in ds.FIELDS}, confirmation=confirmation)
        digest = p.digest(ds.message(doc))
        review = "/note\n\nQUALIFICATION-REVIEW/1 "+digest
        cfg.update(formal=dict(id=doc["source_id"],revision=1,sha=digest),
                   review_ref=dict(id=identity("review/"+action),revision=1,sha=p.digest(review.encode())))
        yield cfg, confirmation, review


def seed():
    cfg = synthetic_rules()[1]
    issue = cfg["issue"]
    print(f"UPDATE issue SET project_id='{p.PROJECT}' WHERE id='{issue}';")
    print(f"INSERT INTO agent_task_queue VALUES ('{REVIEW_TASK}','{issue}','{p.REVIEWER}','completed','2026-12-16T01:00:00Z','2026-12-16T01:05:00Z');")
    for grant,_,text in fixtures():
        print(f"""INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,source_task_id,created_at)
              VALUES ('{grant['review_ref']['id']}','{p.WORKSPACE}','{issue}','agent','{p.REVIEWER}',
              $review${text}$review$,'{REVIEW_TASK}','2026-12-16T01:02:00Z');""")


class Effects(unittest.TestCase):
    def test_same_take_independent_task(self):
        take = writer.T001_SUBJECT
        old = dict(take, issue_id="01a29102-9ef6-7976-830f-79c2f0d475af",
                   grant_id="01a2918a-9da3-7108-a738-62455f384c02")
        def op(s):
            return writer.operation("recording.produce", s, take["project_id"])
        self.assertEqual(op(old), op(take))
        self.assertEqual(protocol.digest(writer.canonical([op(take)])),
                         "5e718c6c130b18dcdd1edbc6172ddb15ab2a3e9568eb5d255f46ad7a1c8a1bb3")
        cfg = dict(auto_bound=True, action="recording.produce", max_uses=1,
                   purpose="episode_first_take", valid_until="2027-01-03T03:41:00Z",
                   agent="956acca2-b8a6-4c52-92fa-3718de77abb7", subjects=[take],
                   executions=[op(take)], issue=take["issue_id"],
                   project=take["project_id"], workspace=take["workspace_id"])
        a.check_first_take(cfg, op(take))
        for altered in (dict(old,resource="other"), dict(take,operation_id="different")):
            with self.assertRaises(ValueError):
                a.check_first_take(dict(cfg,issue=TASK,subjects=[altered]), op(altered))
        other = dict(take,issue_id=TASK,operation_id="other",version="other")
        a.check_first_take(dict(cfg,issue=TASK,subjects=[other]), op(other))
        for change in [dict(agent=TASK), dict(issue=old["issue_id"], subjects=[old]),
                       dict(valid_until=None), dict(valid_until="2027-01-03T03:41:01Z"),
                       dict(max_uses=2), dict(auto_bound=False), dict(purpose="other")]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                a.check_first_take(dict(cfg, **change), op(take))
        for key in take:
            altered = dict(take, **{key:"different"})
            self.assertNotEqual(op(altered), op(take))
            with self.assertRaises(ValueError):
                a.check_first_take(dict(cfg, subjects=[altered]), op(take))
        for mode in ("prepare", "consume"):
            for action, execution in (("recording.claim","26fc3545-3233-57d6-b6f6-716004b6a751"),
                                      ("recording.claim",TASK), ("recording.produce",TASK)):
                with patch.object(a.p,"parse",return_value=(dict(cfg,action=action),[])), \
                     patch.object(a.native,"query") as query, self.assertRaises(ValueError):
                    a.authorize(dict(mode=mode,scope=next(iter(a.p.RULES)),execution=execution),"synthetic")
                query.assert_not_called()

    def test_missing_binding(self):
        for action in (*ACTIONS, "issue.read", "untrusted"):
            with self.assertRaises(PermissionError):
                writer.run_protected(action,SUBJECT,lambda: self.fail("unbound writer ran"))

    @unittest.skipUnless(os.getenv("GUARD_SYNTHETIC")=="1","disposable database only")
    def test_chain(self):
        run = subprocess.run
        def wrapped(cmd, **kw):
            if cmd[0] == "/usr/bin/openssl":
                self.assertTrue(kw["input"].startswith(b"guard.dispatch/v1\n"))
                return subprocess.CompletedProcess(cmd,0,stdout=b"test-signature")
            return sql(kw["input"],"release_guard_reader")
        def sql(text,user="multica"):
            return run(["docker","exec","-i","clou170-pgcheck-61217","psql","-XqAtw","-v",
                        "ON_ERROR_STOP=1","-U",user,"-d","effects"],input=text,capture_output=True,
                       timeout=12,check=True)
        self.assertEqual(sql(b"SELECT current_database()").stdout.strip(),b"effects")
        for cfg,confirmation,_ in fixtures():
            sql(statement(cfg,confirmation).encode())
        # The SQL-only suite also injects an illegal L3 binding to check denial.
        sql(Path(__file__).with_name("delegation_fixture.sql").read_bytes().replace(b",'test.media.publish'", b""))
        rules=json.loads(sql(b"SELECT json_agg(config) FROM release_guard.origin").stdout)
        def transport(token,req):
            return a.authorize(req,token)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"bindings.json").write_bytes(protocol.encode(rules))
            policies=protocol.bindings(root/"bindings.json")
            with patch.object(writer,"ROOT",root), patch.object(protocol,"RULES",policies), patch.dict(
                os.environ, MULTICA_TASK_ID=TASK,MULTICA_TOKEN="fixture2",MULTICA_AGENT_ID=p.OWNER
            ), patch.object(writer,"native_identity",return_value=(TASK,"fixture2")), patch.object(
                writer,"request",side_effect=transport
            ), patch.object(a.native,"allowed",return_value=True), patch.object(
                a.native.subprocess,"run",side_effect=wrapped
            ):
                # No enrollment or bespoke source code for a different workspace-visible project.
                sql(f"UPDATE issue SET project_id='22222222-2222-4222-8222-222222222222' WHERE id='{rules[0]['issue']}'".encode())
                self.assertEqual(writer.resolve("cover.claim")[2], [])
                with self.assertRaises(PermissionError):
                    writer.run_protected("cover.claim",SUBJECT,lambda:self.fail("inherited permission"))
                sql(f"UPDATE issue SET project_id='{p.PROJECT}' WHERE id='{rules[0]['issue']}'".encode())
                service_key="b"*64
                registry=root/"delegates.json"
                registry.write_bytes(protocol.encode({protocol.digest(service_key.encode()):"cloud-dot"}))
                sql(b"ALTER TABLE release_guard.ticket DISABLE TRIGGER guard_delegated_ticket")
                with self.assertRaises(PermissionError):
                    writer.run_protected("cover.claim",SUBJECT,lambda:self.fail("missing trigger"))
                sql(b"ALTER TABLE release_guard.ticket ENABLE TRIGGER guard_delegated_ticket")
                with self.assertRaisesRegex(PermissionError, "CalledProcessError"):
                    writer.run_protected("cover.claim",SUBJECT,lambda:self.fail("no approval"))
                with patch.object(delegated,"DIRECTORY",registry):
                    for scope in ("cover.claim","recording.claim"):
                        rid=sql(("SELECT request_id FROM release_guard.delegation_request WHERE scope='test."+scope+"'").encode()).stdout.decode().strip()
                        args=dict(request_id=rid,revision=1,choice="approve",reason="fixture")
                        body=protocol.encode(args)
                        self.assertIsNone(delegated.decide("c"*64,body))
                        with self.assertRaises(ValueError):
                            delegated.decide(service_key, protocol.encode(dict(args,actor="spoof")))
                        for _ in range(2):
                            self.assertEqual(delegated.decide(service_key,body)["status"],"approve")
                for action in ACTIONS:
                    dest=root/action
                    effect=lambda:dest.write_text(action)
                    with self.assertRaises(PermissionError):
                        writer.run_protected(action,dict(SUBJECT,version="changed"),effect)
                    self.assertFalse(dest.exists())
                    if action=="sample.adopt":
                        self.assertEqual(writer.run_delegated(action,SUBJECT,"1"*64,
                            lambda sig,task:effect() if sig and task==TASK else None),len(action))
                    else:
                        self.assertEqual(writer.run_protected(action,SUBJECT,effect),len(action))
                    self.assertEqual(dest.read_text(),action)
                    with self.assertRaises(PermissionError):
                        writer.run_protected(action,SUBJECT,lambda:self.fail("replayed"))
                other=dict(SUBJECT,resource="fixture-02")
                def interrupted():
                    (root/"partial").write_text("written")
                    raise TimeoutError()
                with self.assertRaises(TimeoutError):
                    writer.run_protected("media.publish",other,interrupted)
                with self.assertRaises(PermissionError):
                    writer.run_protected("media.publish",other,lambda:self.fail("repeated after timeout"))
                self.assertEqual(sql(b"SELECT count(*) FROM release_guard.execution").stdout.strip(),b"12")
                self.assertEqual(sql(b"SELECT count(*) FROM release_guard.writer_report").stdout.strip(),b"11")


if __name__ == "__main__":
    if sys.argv[1:] == ["seed"]:
        seed()
    elif sys.argv[1:] == ["evidence"]:
        for cfg,confirmation,_ in fixtures():
            print(statement(cfg,confirmation))
    elif sys.argv[1:] == ["bindings"]:
        print(json.dumps([cfg for cfg,_,_ in fixtures()]))
    else:
        unittest.main()
