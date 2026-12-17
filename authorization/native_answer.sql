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
   WHEN answer ~ '^(可以|同意|批准|好的?)[，,。.]?(但|但是|不过)?(只|仅|限于|前提是|条件是|除非|不得|不能|必须|最多|不超过).+[。.!！]*$'
        AND answer !~ '([?？]|暂停|撤回|取消|撤销|不同意|不要执行|不执行|暂缓)' THEN 'limited'
   WHEN answer ~ '^(可以|同意|批准|我同意|我批准|好的|好|同意执行|批准执行)([,，。.]?(就)?(按(你|您)的建议(执行|办|推进)|按这个(办|执行)|这么办|这样办))?[。.!！]*$'
     THEN 'yes'
   WHEN action_name IN ('sample.adopt','cover.adopt') AND option_label='B'
        AND translate(answer,'Ｂ','B') ~ '^((自然[,，。.]?)?采用B|B(比较|更)?自然[,，。.]?就用B)[。.!！]*$' THEN 'yes'
   ELSE 'unclear'
 END FROM normalized
$$;
REVOKE ALL ON FUNCTION release_guard.native_answer(text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.native_answer(text,text,text) TO release_guard_owner;

-- Read-only classification. Choice labels must occur in the question. A numbered
-- option remains numbered, never silently mapped to A/B or to an authorization.
CREATE OR REPLACE FUNCTION release_guard.reply_meaning(question text,body text,kind text)
RETURNS jsonb LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE
 a text := translate(regexp_replace(body, '[[:space:]　 ]+', '', 'g'),'ＡＢＣＤ','ABCD');
 q text := translate(question,'ＡＢＣＤ','ABCD');
 intent text := release_guard.native_answer(body,kind,NULL);
 selected text;
BEGIN
 IF intent IN ('reject','pause','revoke','limited','neutral') THEN
   RETURN jsonb_build_object('intent',intent,'option',NULL);
 END IF;
 IF kind IN ('choice','adoption') THEN
   selected:=substring(a FROM '^(?:我)?(?:就)?(?:采用|选择|选|用|按)?([A-Z]|方案[一二三四五六七八九十]|方案[1-9])(?:办|执行)?[。.!！]*$');
   -- Ordinals require an unambiguous, explicitly ordered pair in the original.
   IF a ~ '^(我)?(就)?(采用|选择|选|用)?第(二|2)(种|个|项|套)(方案)?[。.!！]*$' THEN
     IF q ~ '方案一.+方案二' AND q !~ '方案二十|方案二.*方案二|方案二.*方案一' THEN selected:='方案二';
     ELSIF q ~ '方案1[^0-9]+方案2([^0-9]|$)' AND q !~ '方案2.*方案[12]' THEN selected:='方案2';
     ELSIF q ~ '^(选择|采用|选|用)?[[:space:]]*A[[:space:]]*(还是|或|、|/)[[:space:]]*B[？?]?$' THEN selected:='B';
     END IF;
   END IF;
   IF selected IS NULL AND a ~ '^[A-Z](比较|更)?自然[,，。.]?就用[A-Z][。.!！]*$'
      AND left(a,1)=substring(a FROM '就用([A-Z])') THEN selected:=left(a,1); END IF;
   IF selected IS NOT NULL AND q ~ '(方案|采用|选|样板|哪个|还是|或|哪一|用哪)'
      AND q !~ '(不得|禁止|不能|不采用|已撤回|已取消|已排除)'
      AND (CASE WHEN length(selected)=1 THEN q ~ ('(^|[^A-Za-z0-9_])'||selected||'([^A-Za-z0-9_]|$)')
          ELSE q ~ (selected||'([^0-9一二三四五六七八九十百]|$)') END) THEN
     RETURN jsonb_build_object('intent','select','option',selected);
   END IF;
   intent:='unclear';
 ELSIF kind='feedback' THEN
   intent:=CASE WHEN q ~ '(反馈|完整|清晰|听感|试听|验收|听起来|效果)' AND
     a ~ '^((整体|听起来|声音)?(完整|清晰|自然|流畅|节奏合适|尾音完整|没有漏读|没有重复|没有截断))([,，、。]?(完整|清晰|自然|流畅|节奏合适|尾音完整|没有漏读|没有重复|没有截断))*[。.!！]*$'
     THEN 'feedback' ELSE 'unclear' END;
 ELSIF kind='continuation' THEN
   IF q !~ '(继续|接续|跟进|推进)' OR q ~ '(不要|不继续|是否暂停|是否停止|停止还是)' THEN intent:='unclear';
   ELSIF a ~ '^((好|好的|可以|同意)[,，。.]?)?(请)?(就)?(按(你|您)的建议)?继续(推进|处理|跟进|核查|核对)?[。.!！]*$' THEN intent:='yes'; END IF;
 ELSIF kind='stop' AND intent='yes' THEN
   intent:=CASE WHEN q ~ '^是否(立即)?(暂停|暂缓|停止)(执行|办理|操作)?[？?]?$' THEN 'pause'
                WHEN q ~ '^是否(立即)?撤销(授权|许可)?[？?]?$' THEN 'revoke' ELSE 'unclear' END;
 END IF;
 RETURN jsonb_build_object('intent',intent,'option',NULL);
END $$;
REVOKE ALL ON FUNCTION release_guard.reply_meaning(text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.reply_meaning(text,text,text) TO release_guard_owner;
