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
   WHEN answer ~ '^((收到|可以|同意|批准)[,，。.]?(但|但是)?)?(请|立即|现在)?(撤销|撤回|收回|取消)(本次|这次|该|原|之前的|此前的|先前的)?(授权|许可|批准)?[。.!！]*$' THEN 'revoke'
   WHEN answer ~ '^((收到|可以|同意|批准)[,，。.]?(按你的建议执行[,，。.])?(但|但是)?)?(请|立即|现在)?(先|暂时)?(暂停(执行|授权|操作)?|暂缓(执行)?|等一下|(不要|别)(执行|发|发布|操作|继续))[。.!！]*$' THEN 'pause'
   WHEN answer ~ '^(我)?(不同意|不批准|不可以|拒绝|不允许|否决)[。.!！]*$' THEN 'reject'
   WHEN answer ~ '^((可以|同意|批准)[,，。.]?(但|但是)?)?((只限|仅限|限|最多|只允许|只批准)([一二两三四五六七八九十]+|[0-9]+)(次|轮)|仅限本次|前提是免费)[。.!！]*$' THEN 'limited'
   WHEN answer ~ '^(可以|同意|批准|好的?)[，,。.]?(但|但是|不过)?(只|仅|限于|前提是|条件是|除非|不得|不能|必须|最多|不超过).+[。.!！]*$'
        AND answer !~ '([?？]|暂停|撤回|取消|撤销|不同意|不要执行|不执行|暂缓)' THEN 'limited'
   -- A single paired delimiter around a complete short answer. No embedded quotation or suffix.
   WHEN answer ~ '^「(可以|同意|批准)」[。.!！]*$' THEN 'yes'
   WHEN answer ~ '^(可以|同意|批准|我同意|我批准|好的|好|同意执行|批准执行)([,，。.]?(就)?(按(你|您)的建议(执行|办|推进)|按这个(办|执行)|这么办|这样办))?[。.!！]*$'
     THEN 'yes'
   WHEN action_name IN ('sample.adopt','cover.adopt') AND option_label='B'
        AND translate(answer,'Ｂ','B') ~ '^((自然[,，。.]?)?采用B|B(比较|更)?自然[,，。.]?就用B)[。.!！]*$' THEN 'yes'
   ELSE 'unclear'
 END FROM normalized
$$;
REVOKE ALL ON FUNCTION release_guard.native_answer(text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.native_answer(text,text,text) TO release_guard_owner;

-- Candidate order belongs to the original question. Use a machine-generated
-- suffix for named options. Plain questions must enumerate the entire list.
CREATE OR REPLACE FUNCTION release_guard.pick_candidate(q text,a text)
RETURNS text LANGUAGE plpgsql IMMUTABLE STRICT SET search_path=pg_catalog AS $$
DECLARE
 opts jsonb; item jsonb; ids text[] := '{}'; labels text[] := '{}';
 names text[] := '{}'; token text; ord text; pos integer; matches text[];
 marker text := E'\nCANDIDATES/1 ';
BEGIN
 IF length(a)>160 OR length(q)>16000 OR q ~ '(不得|禁止|不能|不采用|已撤回|已取消|已排除)' THEN RETURN NULL; END IF;
 IF strpos(q,marker)>0 THEN
   IF strpos(split_part(q,marker,1),'CANDIDATES/')>0 OR cardinality(string_to_array(q,marker))<>2
      OR NOT (split_part(q,marker,2) IS JSON ARRAY WITH UNIQUE KEYS) THEN RETURN NULL; END IF;
   opts:=split_part(q,marker,2)::jsonb;
   FOR item IN SELECT value FROM jsonb_array_elements(opts) LOOP
     IF jsonb_typeof(item)<>'object' OR jsonb_typeof(item->'id') IS DISTINCT FROM 'string'
        OR jsonb_typeof(item->'label') IS DISTINCT FROM 'string'
        OR item->>'id' !~ '^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$'
        OR item->>'label' !~ '^([A-Z]|方案[一二三四五六七八九十1-9])$'
        OR (item?'name' AND (jsonb_typeof(item->'name')<>'string' OR length(item->>'name') NOT BETWEEN 1 AND 64))
        OR item->>'id'=ANY(ids) OR item->>'label'=ANY(labels) THEN RETURN NULL; END IF;
     ids:=array_append(ids,item->>'id');
     labels:=array_append(labels,item->>'label');
     names:=array_append(names,item->>'name');
   END LOOP;
 ELSE
   q:=translate(regexp_replace(q,'[[:space:]　 ]+','','g'),'ＡＢＣＤ','ABCD');
   IF q !~ '^(请)?(选择|采用|选|用|候选|方案)?[：:]?([A-Z]|方案[一二三四五六七八九十1-9])((还是|或者|或|、|/|，|,)([A-Z]|方案[一二三四五六七八九十1-9]))+[？?]?$' THEN RETURN NULL; END IF;
   SELECT array_agg(m[1] ORDER BY n) INTO labels FROM regexp_matches(q,'([A-Z]|方案[一二三四五六七八九十1-9])','g') WITH ORDINALITY AS r(m,n);
   ids:=labels;
 END IF;
 IF cardinality(ids) NOT BETWEEN 2 AND 99 OR cardinality(ids)<>(SELECT count(DISTINCT x) FROM unnest(ids) x) THEN RETURN NULL; END IF;
 token:=substring(a FROM '^(?:我)?(?:就)?(?:采用|选择|选|用|按)?([^,，。.!！?？]+?)(?:办|执行)?[。.!！]*$');
 IF a ~ '^[A-Z](比较|更)?自然[,，。.]?就用[A-Z][。.!！]*$'
    AND left(a,1)=substring(a FROM '就用([A-Z])') THEN token:=left(a,1); END IF;
 ord:=substring(token FROM '^第([一二三四五六七八九十]|[1-9][0-9]?)(?:种|个|项|套)(?:方案)?$');
 IF ord IS NOT NULL THEN
   pos:=CASE WHEN ord ~ '^[0-9]+$' THEN ord::integer ELSE strpos('一二三四五六七八九十',ord) END;
 END IF;
 SELECT array_agg(ids[n]) INTO matches FROM generate_subscripts(ids,1) n
 WHERE token=labels[n] OR token=names[n] OR n=pos;
 IF cardinality(matches)=1 THEN RETURN matches[1]; END IF;
 RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION release_guard.pick_candidate(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.pick_candidate(text,text) TO release_guard_owner;

CREATE OR REPLACE FUNCTION release_guard.reply_meaning(question text,body text,kind text)
RETURNS jsonb LANGUAGE plpgsql IMMUTABLE SET search_path=pg_catalog AS $$
DECLARE
 a text := translate(regexp_replace(body, '[[:space:]　 ]+', '', 'g'),'ＡＢＣＤ','ABCD');
 q text := translate(question,'ＡＢＣＤ','ABCD');
 intent text := release_guard.native_answer(body,kind,NULL);
 selected text; term text; polarity text; aspects jsonb := '[]'; categories text[] := '{}';
BEGIN
 IF intent IN ('reject','pause','revoke','limited','neutral') THEN
   RETURN jsonb_build_object('intent',intent,'option',NULL);
 END IF;
 IF kind IN ('choice','adoption') THEN
   selected:=release_guard.pick_candidate(question,a);
   intent:=CASE WHEN selected IS NOT NULL THEN 'select' ELSE 'unclear' END;
 ELSIF kind='feedback' THEN
   IF q ~ '(反馈|完整|清晰|听感|试听|验收|听起来|效果)' AND length(a)<=256 THEN
     FOREACH term IN ARRAY regexp_split_to_array(rtrim(a,'。.!！'),'[,，、。;；]+(?:但是|但|不过)?|但是|但|不过') LOOP
       polarity:=CASE
         WHEN term ~ '^(整体|听起来|声音)?(完整|清晰|自然|流畅|节奏合适|尾音完整|没有漏读|没有重复|没有截断)$' THEN 'positive'
         WHEN term ~ '^(整体|听起来|声音|尾音)?(不够?|没那么)(完整|清晰|自然|流畅|合适)$|^(有)?(漏读|重复|截断|杂音|跳音)$' THEN 'negative'
         WHEN term ~ '^(需要|需|前提是|仅限|只限|如果|除非|还需|须).+$' THEN 'conditional'
         END;
       IF polarity IS NULL THEN RETURN jsonb_build_object('intent','unclear','option',NULL); END IF;
       categories:=array_append(categories,polarity);
       aspects:=aspects||jsonb_build_array(jsonb_build_object('text',CASE WHEN polarity='conditional' THEN '附条件' ELSE term END,'polarity',polarity));
     END LOOP;
     IF cardinality(categories)>0 THEN
       RETURN jsonb_build_object('intent','feedback','option',NULL,'aspects',aspects,'polarity',
         CASE WHEN 'conditional'=ANY(categories) THEN 'conditional'
              WHEN 'positive'=ANY(categories) AND 'negative'=ANY(categories) THEN 'mixed' ELSE categories[1] END);
     END IF;
   END IF;
   intent:='unclear';
 ELSIF kind='continuation' THEN
   IF q !~ '(继续|接续|跟进|推进)' OR q ~ '(不要|不继续|是否暂停|是否停止|停止还是)' THEN intent:='unclear';
   ELSIF a ~ '^((好|好的|可以|同意)[,，。.]?)?先(核对|核查|检查|确认)(后|再|后再)(继续)?(推进|处理|跟进)[。.!！]*$' THEN
     RETURN jsonb_build_object('intent','conditional','option',NULL,'condition','verify_first');
   ELSIF a ~ '^((好|好的|可以|同意)[,，。.]?)?(请)?(就)?(按(你|您)的建议)?继续(推进|处理|跟进|核查|核对)?[。.!！]*$' THEN intent:='yes'; END IF;
 ELSIF kind='stop' AND intent='yes' THEN
   intent:=CASE WHEN q ~ '^是否(立即)?(暂停|暂缓|停止)(执行|办理|操作)?[？?]?$' THEN 'pause'
                WHEN q ~ '^是否(立即)?撤销(授权|许可)?[？?]?$' THEN 'revoke' ELSE 'unclear' END;
 END IF;
 RETURN jsonb_build_object('intent',intent,'option',selected);
END $$;
REVOKE ALL ON FUNCTION release_guard.reply_meaning(text,text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION release_guard.reply_meaning(text,text,text) TO release_guard_owner;
