"""Only for the disposable PostgreSQL container created by check-native-sources.sh."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4, UUID
import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parents[1]/"deployment/fanren-audio/qualification"))
from evidence import authority as issuer
import authority as guard

run = subprocess.run


def uid():
    return str(uuid4())


def sql(statement, role="multica"):
    return run(["docker","exec","-i","guard-native-test","psql","-U",role,"-d","synthetic",
                "-XqAtw","-v","ON_ERROR_STOP=1"],input=statement.encode(),capture_output=True,check=True).stdout.decode().strip()


@unittest.skipUnless(os.getenv("GUARD_SYNTHETIC")=="1","requires isolated database")
class Enrollment(unittest.TestCase):
    def test_source(self):
        self.assertEqual(sql("select current_database()"),"synthetic")
        ws,proj,card,agent,owner,peer,task,user,qid,aid = (uid() for _ in range(10))
        key = "native_"+UUID(aid).hex
        now = datetime.now(timezone.utc)
        iso = lambda offset: (now + timedelta(seconds=offset)).strftime("%Y-%m-%dT%H:%M:%SZ")
        payload = dict(workspace=ws,project=proj,issue=card,agent=agent,action="qualification.register",
                       purpose="isolated",candidate="a"*64,policy="c"*64,approver=owner,
                       level=2,independent=True,max_uses=2,valid_from=iso(-300),valid_until=iso(1800))
        question=issuer.question(payload)
        digest=lambda s:sha256(s.encode()).hexdigest()
        reply="可以"
        confirm=dict(channel="multica",meaning="explicit_grant",respondent=owner,question_id=qid,reply_id=aid,
                     question_revision=1,reply_revision=1,question_sha256=digest(question),reply_sha256=digest(reply))
        sql(f"""INSERT INTO project VALUES ('{proj}','{ws}','agent','{agent}','workspace',NULL);
          INSERT INTO issue VALUES ('{card}','{ws}','{proj}','agent','{agent}','in_progress',1);
          INSERT INTO agent VALUES ('{agent}','{ws}',NULL,NULL),('{peer}','{ws}',NULL,NULL);
          INSERT INTO member(workspace_id,user_id,role) VALUES ('{ws}','{owner}','owner'),('{ws}','{user}','member');
          INSERT INTO agent_task_queue VALUES ('{task}','{card}','{agent}','running',now(),NULL);
          INSERT INTO task_token(token_hash,task_id,workspace_id,user_id,agent_id,expires_at)
           VALUES ('{digest("fixture")}','{task}','{ws}','{user}','{agent}',now()+interval '1 hour');
          SELECT guard_evidence.enable_native('{ws}');
          INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,created_at)
            VALUES ('{qid}','{ws}','{card}','agent','{agent}',$q${question}$q$,now()-interval '2 minutes');
          INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,content,parent_id,created_at)
            VALUES ('{aid}','{ws}','{card}','member','{owner}','{reply}','{qid}',now()-interval '1 minute');""")
        def issue(n,status):
            doc=dict(logical_id=key,source_id=aid,payload=payload,confirmation=confirm,revision=n,state=status)
            with tempfile.TemporaryDirectory() as d:
                root=Path(d)
                def openssl(*args):
                    return subprocess.check_output(["openssl",*args],cwd=root)
                (root/"k").write_bytes(private)
                (root/"msg").write_bytes(issuer.message(doc))
                sig=openssl("pkeyutl","-sign","-inkey","k","-rawin","-in","msg")
                doc["signature"]=base64.b64encode(sig).decode()
                registry=root/"policy"
                registry.write_text(json.dumps([policy]))
                verified,h,reviewer=issuer.verified_import(json.dumps(doc).encode(),registry)
                raw=json.dumps(verified).encode().hex()
                return f"SELECT guard_evidence.enroll_verified(convert_from(decode('{raw}','hex'),'UTF8')::jsonb,'{h}','{reviewer}');", h
        with tempfile.TemporaryDirectory() as d:
            private=subprocess.check_output(["openssl","genpkey","-algorithm","ed25519"],cwd=d)
            public=subprocess.check_output(["openssl","pkey","-pubout","-outform","DER"],input=private,cwd=d)[-32:]
        policy={k:payload[k] for k in ("workspace","approver","action","policy","purpose","max_uses")}
        policy.update(reviewer=peer,public_key=base64.b64encode(public).decode(),max_valid_seconds=3600)
        statement,h=issue(1,"active")
        with self.assertRaises(subprocess.CalledProcessError):
            sql(statement,"release_guard_reader")
        for wrong,restore in [
            (f"UPDATE issue SET project_id='{uid()}' WHERE id='{card}'",f"UPDATE issue SET project_id='{proj}' WHERE id='{card}'"),
            (f"UPDATE member SET role='member' WHERE user_id='{owner}'",f"UPDATE member SET role='owner' WHERE user_id='{owner}'"),
            (f"UPDATE comment SET parent_id=NULL WHERE id='{aid}'",f"UPDATE comment SET parent_id='{qid}' WHERE id='{aid}'"),
            (f"INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,parent_id,content) VALUES(gen_random_uuid(),'{ws}','{card}','member','{owner}','{qid}','不同意')",
             f"DELETE FROM comment WHERE parent_id='{qid}' AND id<>'{aid}'")]:
            sql(wrong)
            with self.assertRaises(subprocess.CalledProcessError):
                sql(statement)
            sql(restore)
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(sql,[statement,statement])),["stored","unchanged"])
        self.assertEqual(sql(f"SELECT count(*) FROM release_guard.sources WHERE scope='{key}'"),"1")
        def reader(cmd,**kwargs):
            if cmd[0]=="openssl":
                return run(cmd,**kwargs)
            assert cmd[0]=="psql"
            return run(["docker","exec","-i","guard-native-test","psql","-U","release_guard_reader",
                        "-d","synthetic","-XqAtw","-v","ON_ERROR_STOP=1"],input=kwargs["input"],capture_output=True,check=True)
        def review(h):
            rid,rt=uid(),uid()
            body="/note\n\nQUALIFICATION-REVIEW/1 "+h
            sql(f"""BEGIN;INSERT INTO agent_task_queue VALUES ('{rt}','{card}','{peer}','completed',now()-interval '2 seconds',now());
                INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,source_task_id,content)
                VALUES ('{rid}','{ws}','{card}','agent','{peer}','{rt}',$q${body}$q$);COMMIT;""")
            return dict(id=rid,revision=1,sha=digest(body))
        with patch.object(guard.native,"allowed",return_value=True),patch.object(guard.native.subprocess,"run",side_effect=reader):
            action=payload["action"]
            resolved=guard.resolve(dict(mode="resolve",task=task,action=action),"fixture")
            self.assertEqual([c["id"] for c in resolved["bindings"]],[key])
            req=dict(scope=key,task=task,mode="prepare",version=None,ticket=None,execution=uid(),references=dict(review=review(h)))
            def call(req):
                return guard.authorize(req,"fixture")
            def prepare(req):
                ans=call(req)
                self.assertEqual(ans["result"],"prepared",ans["reasons"])
                return dict(req,mode="consume",version=ans["version"],ticket=ans["ticket"])
            once=prepare(req)
            self.assertEqual(call(once)["remaining"],1)
            self.assertEqual(call(once)["result"],"blocked")
            req.update(execution=uid())
            old=prepare(req)
            sql(f"UPDATE member SET role='member' WHERE user_id='{owner}'")
            self.assertEqual(call(old)["result"],"blocked")
            sql(f"UPDATE member SET role='owner' WHERE user_id='{owner}'")
            self.assertEqual(call(old)["result"],"blocked")
            sql(f"UPDATE release_guard.origin SET suspended=true WHERE scope='{key}'")
            sql(issue(2,"paused")[0])
            self.assertEqual(call(old)["result"],"blocked")
            resumed,h=issue(3,"active")
            sql(resumed)
            self.assertEqual(sql(f"SELECT suspended FROM release_guard.origin WHERE scope='{key}'"),"t")
            sql(f"UPDATE release_guard.origin SET suspended=false WHERE scope='{key}'")
            self.assertEqual(call(old)["result"],"blocked")
            self.assertEqual(call(req)["remaining"],1)
            with self.assertRaises(subprocess.CalledProcessError):
                sql(statement)
            req.update(references=dict(review=review(h)))
            sql(f"UPDATE release_guard.ticket SET expires_at=now()-interval '1 second' WHERE execution='{old['execution']}'")
            ready=prepare(req)
            self.assertEqual(ready["execution"],old["execution"])
            self.assertEqual(call(old)["result"],"blocked")
            sql(f"INSERT INTO comment(id,workspace_id,issue_id,author_type,author_id,parent_id,content) "
                f"VALUES(gen_random_uuid(),'{ws}','{card}','member','{owner}','{aid}','请撤销此次授权')")
            self.assertIn("revoked_or_ambiguous",call(ready)["reasons"])
            sql(f"UPDATE comment SET revision=2 WHERE id='{aid}'")
            self.assertEqual(call(ready)["result"],"blocked")
            sql(issue(4,"revoked")[0])
            with self.assertRaises(subprocess.CalledProcessError):
                sql(issue(5,"active")[0])
            self.assertEqual(sql(f"SELECT count(*) FROM release_guard.execution WHERE scope='{key}'"),"1")


if __name__=="__main__":
    unittest.main()
