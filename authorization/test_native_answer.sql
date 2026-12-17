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
