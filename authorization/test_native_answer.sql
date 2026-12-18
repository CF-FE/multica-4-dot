-- Synthetic text only. Failure stops psql when ON_ERROR_STOP is set.
DO $test$
DECLARE mismatch record;
BEGIN
 FOR mismatch IN
   SELECT * FROM (VALUES
    ('可以。','qualification.register',NULL,'yes'),
    ('可以，按你的建议执行','recording.rework',NULL,'yes'),
    ('同意，就按这个办','cover.claim',NULL,'yes'),
    (E'　同意，\n 就按这个办！\t','episode.accept',NULL,'yes'),
    ('批准！','media.publish',NULL,'yes'),
    ('采用 B','sample.adopt','B','yes'),
    ('B 比较自然，就用 B。','sample.adopt','B','yes'),
    ('B比较自然就用B','recording.produce','B','unclear'),
    ('B比较自然就用B，只限试听','sample.adopt','B','unclear'),
    ('可以，但只在内部验收','sample.adopt','B','limited'),
    ('自然，采用Ｂ。','cover.adopt','B','yes'),
    ('采用 B','sample.adopt','A','unclear'),
    ('采用 B','cover.adopt',NULL,'unclear'),
    ('采用 B','representative.register','B','unclear'),
    ('采用 B','recording.produce','B','unclear'),
    ('采用 B','media.publish','B','unclear'),
    ('谢谢。','sample.adopt','B','neutral'),
    ('收到，谢谢','recording.batch',NULL,'neutral'),
    ('收到，但暂停','recording.batch',NULL,'pause'),
    ('不同意','cover.claim',NULL,'reject'),
    ('可以，但先不要执行','qualification.register',NULL,'pause'),
    ('暂缓执行！','media.publish',NULL,'pause'),
    ('请撤销本次授权。','sample.adopt','B','revoke'),
    ('取消授权','recording.batch',NULL,'revoke'),
    ('不批准。','media.publish',NULL,'reject'),
    ('只批准 2 次','recording.claim',NULL,'limited'),
    ('批准，最多三轮。','recording.batch',NULL,'limited'),
    ('不要撤销','recording.batch',NULL,'unclear'),
    ('不暂停','media.publish',NULL,'unclear'),
    ('如果不行就暂停','media.publish',NULL,'unclear'),
    ('同意，最多一次吗？','media.publish',NULL,'unclear'),
    ('可以吗？','qualification.register',NULL,'unclear'),
    ('可以？','qualification.register',NULL,'unclear'),
    ('同意，但仅限一次','recording.batch',NULL,'limited'),
    (E'可以。\n撤销','recording.claim',NULL,'revoke'),
    ('可以，按你的建议执行，先别发','media.publish',NULL,'pause'),
    ('可以，改为 A','sample.adopt','B','unclear'),
    ('可以，前提是免费','cover.produce',NULL,'limited'),
    ('可以，再做四轮','recording.batch',NULL,'unclear'),
    ('“批准”','media.publish',NULL,'unclear'),
    (NULL,'recording.produce',NULL,'unclear')
   ) cases(body,action_name,option_label,expected)
   WHERE release_guard.native_answer(body,action_name,option_label) IS DISTINCT FROM expected
 LOOP
   RAISE EXCEPTION 'native answer mismatch: %', mismatch;
 END LOOP;
END $test$;

DO $test$
DECLARE mismatch record;
BEGIN
 FOR mismatch IN
   SELECT * FROM (VALUES
    ('选方案一还是方案二？','采用第二种','choice','select','方案二'),
    ('选择 A 或 B？','采用第二种','choice','select','B'),
    ('选择 B 或 A？','采用第二种','choice','select','A'),
    ('是否继续核查？','按你的建议继续推进','continuation','yes',NULL),
    ('是否新增授权？','按你的建议继续推进','approval','unclear',NULL),
    ('选方案一还是方案二？','方案二','choice','select','方案二'),
    ('方案二十还是方案一？','方案二','choice','unclear',NULL),
    ('选方案一还是方案二？','方案二，但先不要执行','choice','unclear',NULL),
    ('采用 A 还是 B？','B 比较自然，就用 B。','adoption','select','B'),
    ('采用 A 还是 B？','B比较自然就用A','choice','unclear',NULL),
    ('采用 A 还是 C？','B比较自然就用B','choice','unclear',NULL),
    ('采用 A 还是 B？','B比较自然就用B','approval','unclear',NULL),
    ('试听反馈如何？','整体完整，清晰，尾音完整。','feedback','feedback',NULL),
    ('试听反馈如何？','完整，但不清晰','feedback','feedback',NULL),
    ('是否继续核对？','好，继续推进。','continuation','yes',NULL),
    ('是否继续核对？','可以，但只限一次。','continuation','limited',NULL),
    ('选 C、B 或 A？','第三种','choice','select','A'),
    ('选 B、A 或 B？','第三种','choice','unclear',NULL),
    ('选 B 或 A？','第三种','choice','unclear',NULL),
    ('选 B 或 A？','方案二','choice','unclear',NULL),
    ('是否继续核对？','可以，先核对再处理','continuation','conditional',NULL),
    ('是否继续核对？','可以，先核对再处理','approval','unclear',NULL),
    ('是否撤销许可？','取消之前的授权','stop','revoke',NULL),
    ('是否撤销许可？','不要取消之前的授权','stop','unclear',NULL),
    ('是否暂停操作？','同意','stop','pause',NULL),
    ('是否撤销许可？','可以','stop','revoke',NULL)
   ) cases(question,body,kind,intent,label)
   WHERE release_guard.reply_meaning(question,body,kind) - ARRAY['aspects','polarity','condition'] IS DISTINCT FROM
         jsonb_build_object('intent',intent,'option',label)
 LOOP
   RAISE EXCEPTION 'reply meaning mismatch: %', mismatch;
 END LOOP;
END $test$;

DO $test$
DECLARE
 q text := E'选择哪种？\nCANDIDATES/1 [{"id":"warm-v2","label":"B","name":"温暖"},{"id":"dry-v1","label":"A","name":"干净"}]';
 r jsonb;
BEGIN
 IF release_guard.reply_meaning(q,'采用第二种','choice')->>'option' IS DISTINCT FROM 'dry-v1'
 OR release_guard.reply_meaning(q,'采用干净','adoption')->>'option' IS DISTINCT FROM 'dry-v1'
 OR release_guard.reply_meaning(q,'B 比较自然，就用 B','choice')->>'option' IS DISTINCT FROM 'warm-v2'
 OR release_guard.reply_meaning(replace(q,'温暖','干净'),'采用干净','choice')->>'intent' IS DISTINCT FROM 'unclear'
 OR release_guard.reply_meaning(q,'采用第一种，但暂缓','choice')->>'intent' IS DISTINCT FROM 'unclear'
 OR release_guard.reply_meaning(replace(q,'dry-v1','warm-v2'),'采用第二种','choice')->>'intent' IS DISTINCT FROM 'unclear'
 THEN RAISE EXCEPTION 'ordered candidate mismatch'; END IF;
 r:=release_guard.reply_meaning('试听反馈如何？','完整，但不清晰','feedback');
 IF r->>'polarity' IS DISTINCT FROM 'mixed' OR r#>>'{aspects,1,polarity}' IS DISTINCT FROM 'negative'
 OR r#>>'{aspects,1,text}' IS DISTINCT FROM '不清晰'
 OR release_guard.reply_meaning('试听反馈如何？','不清晰','feedback')->>'polarity' IS DISTINCT FROM 'negative'
 OR release_guard.reply_meaning('试听反馈如何？','清晰，但需补录','feedback')->>'polarity' IS DISTINCT FROM 'conditional'
 OR release_guard.reply_meaning('是否继续？','可以，先核对再处理','continuation')->>'condition' IS DISTINCT FROM 'verify_first'
 THEN RAISE EXCEPTION 'conditional or negative result lost'; END IF;
END $test$;
