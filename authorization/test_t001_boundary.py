"""Render a rollback-only test after check-native-sources.sh's synthetic schema."""
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4


def sha(raw):
    return sha256(raw.encode()).hexdigest()


def fixture():
    ws="e25be43b-82b6-419d-9085-bb5c5700b1af"
    project="be3d81b3-9bbd-4b58-98f6-6180911cea96"
    issue="01a29102-9ef6-7976-830f-79c2f0d475af"
    owner="e4bbeb4b-52ec-44bd-94c1-0795c376ed05"
    agent="5e95d31e-f625-4197-be12-71920608e4ed"
    reviewer="93625c68-ff37-4f69-bc21-5d1c093b9581"
    task=str(uuid4())
    old=[
        ("01a2981e-282e-721b-bfcf-7ec7e0a6b442","01a2981b-a140-73bc-881e-fb1d49bc5a7a",
         agent,"01a2981d-91de-72eb-86a6-f482aeb09517","旧命令 终止","prior-command-failed"),
        ("01a29bca-4faf-7462-9f56-ab454634f22d","01a29bc7-f348-78ad-a7b6-c2bc13607fa8",
         owner,None,"停止旧入口测试，B 继续禁用","B-and-legacy-remain-disabled"),
        ("01a29bfe-a147-7c76-96a1-b2158a2eb70c","01a29bfe-3b9e-70d4-94c1-4c799a779531",
         reviewer,"01a29bfe-3bca-7651-89d8-d9edc97bf2bc","服务，停止时关闭监听","service-lifecycle-description")]
    actions=[
        ("recording.claim","01a29ccf-e83d-76c0-948b-545644402466","01a29cd9-01f4-7700-b24c-f8abd0c80326",
         "26fc3545-3233-57d6-b6f6-716004b6a751"),
        ("recording.produce","01a29ccf-eb29-7f15-b381-bc48aa58836a","01a29cd9-03b8-7b93-97c9-bbb2728d3221",
         "d2e8b55f-2d08-535c-a14b-9b45dd60ca53")]
    source=Path(__file__).with_name("install.sql").read_text()
    fn=source[source.index("CREATE OR REPLACE FUNCTION release_guard.t001_boundary("):
              source.index("REVOKE ALL ON FUNCTION release_guard.t001_boundary")]
    # Replace only the synthetic content digests and move the fixture dates
    # outside the real grant period. Leave the actual binding logic intact.
    fn=fn.replace("2026-12-21T14:08:08Z","2020-01-01T00:00:00Z").replace("2027-01-03T03:41:00Z","2099-01-01T00:00:00Z")
    statements=[f"""
BEGIN;
DO $$ BEGIN IF current_database()<>'synthetic' OR EXISTS (SELECT FROM public.issue WHERE id='{issue}')
 THEN RAISE EXCEPTION 'fresh disposable fixture only'; END IF; END $$;
SET LOCAL ROLE release_guard_owner;
DO $$ BEGIN
 IF current_user <> 'release_guard_owner' OR has_table_privilege('public.comment','SELECT')
    OR has_column_privilege('public.comment','unused','SELECT')
    OR NOT has_column_privilege('public.comment','content','SELECT')
 THEN RAISE EXCEPTION 'expected column-only runtime privileges'; END IF;
END $$;
RESET ROLE;
INSERT INTO issue VALUES ('{issue}','{ws}','{project}','agent','{agent}','in_progress',1);
INSERT INTO agent VALUES ('{agent}','{ws}',NULL,NULL),('{reviewer}','{ws}',NULL,NULL);
INSERT INTO member(workspace_id,user_id,role) VALUES ('{ws}','{owner}','owner');
INSERT INTO agent_task_queue VALUES ('{task}','{issue}','{agent}','running',now()-interval '1 minute',NULL);
INSERT INTO task_token(token_hash,task_id,workspace_id,user_id,agent_id,expires_at)
 VALUES ('synthetic-t001','{task}','{ws}','{owner}','{agent}',now()+interval '1 hour');
SELECT guard_evidence.enable_native('{ws}');
"""]

    def comment(key,author,text,parent=None,run=None,age=0):
        stamp=f"now()-interval '{age} seconds'"
        def ident(value):
            return f"'{value}'" if value else "NULL"
        statements.append(f"""INSERT INTO public.comment
 (id,workspace_id,issue_id,parent_id,author_type,author_id,source_task_id,created_at,updated_at,content)
 VALUES ('{key}','{ws}','{issue}',{ident(parent)},'{'agent' if run else 'member'}',
 '{author}',{ident(run)},{stamp},{stamp},$body${text}$body$);""")

    manifest=[]
    for key,parent,actor,run,text,meaning in old:
        comment(parent,owner,"fixture parent",age=610)
        if run:
            statements.append(f"INSERT INTO agent_task_queue VALUES ('{run}','{issue}','{actor}','completed',now()-interval '11 minutes',now()-interval '9 minutes');")
        comment(key,actor,text,parent,run,600)
        if actor==agent:
            statements.append(f"""UPDATE agent_task_queue SET started_at='2026-12-21 10:20:05.975841+00',
 completed_at='2026-12-21 10:20:42.919369+00' WHERE id='{run}';
 UPDATE comment SET created_at='2026-12-21 10:20:42.926310+00', updated_at='2026-12-21 10:20:42.926310+00'
 WHERE id='{key}';""")
        pin=fn.split(key,1)[1].split(meaning,1)[0].split("'")[-3]
        assert len(pin)==64 and fn.count(pin)==1
        fn=fn.replace(pin,sha(text))
        manifest.append(f"{key} {sha(text)} {meaning}")
    notes=[]
    binds=[]
    for action,qid,aid,execution in actions:
        candidate=sha(json.dumps([execution]))
        request="是否同意以下限定授权？\nAUTHZ-REQUEST/1 "+json.dumps(dict(
            workspace=ws,project=project,issue=issue,agent=agent,reviewer=reviewer,
            purpose="episode_first_take",candidate=candidate,action=action,max_uses=1,
            subjects=[{"resource":"T001_000_089"}],executions=[execution],
            valid_from="2020-01-01T00:00:00Z",valid_until="2099-01-01T00:00:00Z"))
        pin=fn.split(qid,1)[1].split("question_sha:='",1)[1][:64]
        assert fn.count(pin)==1
        fn=fn.replace(pin,sha(request))
        comment(qid,owner,request,age=400)
        comment(aid,owner,"同意",qid,age=300)
        scope="native_"+aid.replace("-","")
        binds.append(f"release_guard.bind_source('synthetic-t001','{task}','{candidate}','episode_first_take','{action}')")
        notes.append((scope,f"{scope} {execution} T001_000_089 new-route-only"))
    process_note="01a29d37-29dc-7289-9662-7e518cec357b"
    parent="01a29d2f-74ea-77e3-98e9-229cddc37b7c"
    text="核对流程，取消②模拟通过前置"
    fn=fn.replace("13a0f07714cf7a81e8962bd4bdc0ab02654246941402973f7a757d1583162013",sha(text))
    fn=fn.replace("timestamptz '2026-12-22 10:06:07.836209+00'","now()-interval '180 seconds'")
    statements.append(fn)

    def expect(expr):
        statements.append(f"DO $$ BEGIN IF ({expr}) IS NOT TRUE THEN RAISE EXCEPTION 'case {len(statements)} failed'; END IF; END $$;")

    def pending(n,count):
        statements.append("SET LOCAL ROLE release_guard_owner;")
        expect(f"""SELECT count(*)={count} FROM release_guard.journal j WHERE scope='{notes[n][0]}'
 AND after_image->>'signals' IS NOT NULL AND release_guard.signal_pending(j)""")
        statements.append("RESET ROLE;")

    expect(f"{binds[0]}->>'reason'='revoked_or_disputed'")
    pending(0,3)
    comment(parent,owner,"fixture parent",age=190)
    statements.append("ALTER TABLE release_guard.journal ALTER COLUMN seq RESTART WITH 3434;")
    comment(process_note,owner,text,parent,age=180)
    pending(0,4)
    manifest.append(f"{process_note} {sha(text)} simulation-prerequisite-only")
    ids=[]
    for n,(_,header) in enumerate(notes):
        key,run,reply=map(str,(uuid4(),uuid4(),uuid4()))
        ids.append(reply)
        comment(key,owner,"/note\n\nT001-BOUNDARY/1 "+header+"\n"+"\n".join(manifest),age=120)
        if not n:
            pending(0,4)
        statements.append(f"INSERT INTO agent_task_queue VALUES ('{run}','{issue}','{reviewer}','completed',now()-interval '90 seconds',now()-interval '30 seconds');")
        comment(reply,reviewer,"/note\n\nT001-BOUNDARY-REVIEW/1 "+header+" "+key+"\n"+"\n".join(manifest),key,run,60)
    # First pair captured on INSERT; second pair arrived before its baseline.
    pending(0,0)
    expect(f"{binds[0]}->>'status'='unchanged'")
    expect(f"{binds[1]}->>'status'='bound'")
    pending(1,0)
    # T001 review condition: both original scopes already exist. No other
    # INSERT, including another statement by this reviewer, may be cleared.
    statements.append("SAVEPOINT coverage; ALTER TABLE release_guard.journal ALTER COLUMN seq SET GENERATED BY DEFAULT;")
    evidence=[["01a29ddd-8c39-756b-bbbf-5a1119f6a589","01a29ddd-061c-7774-93ea-49b512c315f2","01a29ddd-0639-7e25-a9a1-e7b0b7830525","93625c68-ff37-4f69-bc21-5d1c093b9581","cd30dac781ed0c522e4de4e04f8272f8f6cbdc69ff889a8be2817c6b90f8799b",3812],
              ["01a29dde-9ae7-7eae-ae24-b17375423a85","01a29dde-04e1-787e-919b-153e3fad7016","01a29dde-050e-72a1-9a9a-750f0fa8a99f","93625c68-ff37-4f69-bc21-5d1c093b9581","2de7fe24a4c9341b8ca5dd91380aeffed77eb7d50658e26b6ecd15d4d62b3ca8",3816],["01a29ddf-076a-7e94-84a5-f648bb08096d","01a29dde-9ae7-7eae-ae24-b17375423a85","01a29dde-9b18-7c96-b836-f069c268e884","24b84d8a-54b6-4a42-8bf1-221ee61930cd","1520406abc627e95f2a9a376bb60b94cb86edbd1cec7e93b98811b37cd0adbef",3818],["01a29de0-2736-77f5-90cf-b9d020131de7","01a29ddf-9bfc-7f1e-bb45-9f02fa800557","01a29ddf-9c27-7de0-8b84-e524a171b3fb","93625c68-ff37-4f69-bc21-5d1c093b9581","59edd381af731a44ad6847fcc5362a702c58897d29cb35712710b0d7b8c327fd",3824],["01a29de0-67cd-7395-9694-d0bc97644661","01a29de0-2736-77f5-90cf-b9d020131de7","01a29de0-274e-77ba-a9e3-1b472e144e5e","24b84d8a-54b6-4a42-8bf1-221ee61930cd","7e75d7665b4b1671be2bf75a106e7ea015a6423a48b6c14c355d39fafcfbc6ae",3826]]
    for parent in sorted({row[1] for row in evidence}-{row[0] for row in evidence}):
        comment(parent,owner,"fixture parent",age=65)
    new_fn=fn
    lines=fn.split("$coverage$")[1]
    for pos,(cid,parent,source,who,pin,seq) in enumerate(evidence):
        text="服务，停止后恢复，审查未完" if not pos else f"fixed result {pos}"
        new_fn=new_fn.replace(pin,sha(text))
        lines=lines.replace(pin,sha(text))
        statements.append(f"INSERT INTO agent_task_queue VALUES ('{source}','{issue}','{who}','completed',now()-interval '60 seconds',now()-interval '20 seconds');")
        comment(cid,who,text,parent,source,50-pos)
        # Real journal numbers differ from those in the disposable fixture.
        for offset,(scope,_) in enumerate(notes):
            statements.append(f"UPDATE release_guard.journal SET seq={seq+offset} WHERE scope='{scope}' AND comment_id='{cid}';")
    statements.append(new_fn)
    key,run,reply=map(str,(uuid4(),uuid4(),uuid4()))
    comment(key,owner,"/note\n\nT001-COVERAGE/1\n"+lines,age=19)
    pending(0,1)
    pending(1,1)
    statements.append(f"INSERT INTO agent_task_queue VALUES ('{run}','{issue}','{reviewer}','completed',now()-interval '15 seconds',now()-interval '2 seconds');")
    comment(reply,reviewer,"/note\n\nT001-COVERAGE-REVIEW/1 "+key+"\n"+lines.replace('受托逐项','独立逐项'),key,run,8)
    pending(0,0)
    pending(1,0)
    for cid in [x[0] for x in evidence]+[key,reply]:
        statements.append(f"SAVEPOINT edited; UPDATE public.comment SET revision=2 WHERE id='{cid}'; SET LOCAL ROLE release_guard_owner;")
        expect("SELECT count(*)=2 FROM release_guard.journal j WHERE seq IN (3812,3813) AND release_guard.signal_pending(j)")
        statements.append("ROLLBACK TO edited;")
    statements.append("SAVEPOINT wrong; UPDATE release_guard.journal SET after_image=after_image-'source' WHERE seq=3812;")
    pending(0,1)
    pending(1,0)
    statements.append("ROLLBACK TO wrong;")
    comment(str(uuid4()),owner,"停止执行")
    pending(0,1)
    pending(1,1)
    statements.append("ROLLBACK TO coverage;")
    # An old three-item note and an out-of-order fourth item cannot clear the scope.
    for assignment in ("content=split_part(content,chr(10)||'"+process_note+" ',1)",
                       "created_at=now()-interval '185 seconds',updated_at=now()-interval '185 seconds'"):
        statements.append(f"SAVEPOINT undo; UPDATE comment SET {assignment} WHERE id=(SELECT parent_id FROM comment WHERE id='{ids[0]}');")
        pending(0,4)
        pending(1,0)
        statements.append("ROLLBACK TO undo;")
    for n,wrong in ((0,"baseline"),(1,"INSERT")):
        statements.append(f"SAVEPOINT undo; UPDATE release_guard.journal SET event='{wrong}' WHERE scope='{notes[n][0]}' AND comment_id='{process_note}';")
        pending(n,4)
        pending(1-n,0)
        statements.append("ROLLBACK TO undo;")
    statements.append(f"SAVEPOINT undo; DELETE FROM release_guard.journal WHERE seq=3434;")
    pending(0,3)
    pending(1,0)
    statements.append("ROLLBACK TO undo;")
    statements.append(f"SAVEPOINT undo; UPDATE comment SET revision=2 WHERE id='{process_note}';")
    pending(0,5)
    pending(1,5)
    statements.append("ROLLBACK TO undo;")
    for bad in ("NULL","after_image-'parent'","after_image||'{\"stop_kind\":\"pause\"}'::jsonb"):
        statements.append(f"SAVEPOINT undo; UPDATE release_guard.journal SET after_image={bad} WHERE scope='{notes[0][0]}' AND comment_id='{ids[0]}';")
        pending(0,4)
        pending(1,0)
        statements.append("ROLLBACK TO undo;")
    for column in ("started_at","completed_at"):
        statements.append(f"SAVEPOINT undo; UPDATE agent_task_queue SET {column}={column}+interval '1 second' WHERE id='{old[0][3]}';")
        pending(0,4)
        pending(1,4)
        statements.append("ROLLBACK TO undo;")
    statements.append(f"SAVEPOINT undo; UPDATE comment SET created_at=created_at-interval '1 second' WHERE id='{old[0][0]}';")
    # The UPDATE itself retains the original signal, in addition to the four original signals.
    pending(0,5)
    pending(1,5)
    statements.append("ROLLBACK TO undo;")
    for key in (ids[0],old[0][0],actions[0][1],actions[0][2]):
        statements.append(f"SAVEPOINT undo; UPDATE comment SET revision=2,content='changed' WHERE id='{key}';")
        pending(0,4)
        pending(1,4 if key==old[0][0] else 0)
        statements.append("ROLLBACK TO undo;")
    statements.append(f"SAVEPOINT undo; UPDATE agent_task_queue SET status='failed' WHERE id=(SELECT source_task_id FROM comment WHERE id='{ids[1]}');")
    pending(1,4)
    pending(0,0)
    statements.append("ROLLBACK TO undo;")
    comment(str(uuid4()),owner,"停止执行")
    pending(0,1)
    pending(1,1)
    expect("NOT EXISTS(SELECT FROM release_guard.ticket)")
    statements.append("ROLLBACK; SELECT 'T001_ISOLATED_OK';")
    return "\n".join(statements)


if __name__=="__main__":
    print(fixture())
