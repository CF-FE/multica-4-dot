-- Classify only the full direct reply to an already scoped, unique question.
-- Preserve the original bytes for the evidence hash. Never discard a suffix.
CREATE OR REPLACE FUNCTION release_guard.native_answer(body text, action_name text, option_label text)
RETURNS text LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
 WITH normalized AS (
   SELECT regexp_replace(body, '[[:space:]　 ]+', '', 'g') AS answer
 )
 SELECT CASE
   WHEN action_name IS NULL OR action_name='' THEN 'unclear'
   WHEN answer ~ '^(收到|已收到|谢谢|感谢|辛苦了|收到[,，]?谢谢)[。.!！]*$' THEN 'neutral'
   WHEN answer ~ '^((收到|可以|同意|批准)[,，。.]?(但|但是)?)?(请|立即|现在)?(撤销|撤回|收回|取消)(本次|这次|该|原)?(授权|许可|批准)?[。.!！]*$' THEN 'revoke'
   WHEN answer ~ '^((收到|可以|同意|批准)[,，。.]?(按你的建议执行[,，。.])?(但|但是)?)?(请|立即|现在)?(先|暂时)?(暂停(执行|授权|操作)?|暂缓(执行)?|等一下|(不要|别)(执行|发|发布|操作|继续))[。.!！]*$' THEN 'pause'
   WHEN answer ~ '^(我)?(不同意|不批准|不可以|拒绝|不允许|否决)[。.!！]*$' THEN 'reject'
   WHEN answer ~ '^((可以|同意|批准)[,，。.]?(但|但是)?)?((只限|仅限|限|最多|只允许|只批准)([一二两三四五六七八九十]+|[0-9]+)(次|轮)|仅限本次|前提是免费)[。.!！]*$' THEN 'limited'
   WHEN answer ~ '^(可以|同意|批准|我同意|我批准|好的|好|同意执行|批准执行)([,，。.]?(就)?(按(你|您)的建议(执行|办|推进)|按这个(办|执行)|这么办|这样办))?[。.!！]*$'
     THEN 'yes'
   WHEN action_name IN ('sample.adopt','cover.adopt') AND option_label='B'
        AND answer ~ '^(自然[,，。.]?)?采用[BＢ][。.!！]*$' THEN 'yes'
   ELSE 'unclear'
 END FROM normalized
$$;
REVOKE ALL ON FUNCTION release_guard.native_answer(text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.native_answer(text,text,text) TO release_guard_owner;
