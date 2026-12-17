"""Offline MCP bridge. Print synthetic requests or feed the three MCP results on stdin."""
from pathlib import Path
import json
import os
import sys
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

root = Path(__file__).resolve().parent
sys.path[:0] = [str(root), str(root.parent)]
import reply_client
import semantic


def synthetic(name):
    return str(uuid5(NAMESPACE_URL, "reply-semantic-smoke/v1/" + name))


def run(records=None):
    actor = {k:synthetic(k) for k in ("agent","task","issue","workspace","project")}
    requests, results = [], []
    pairs = (("可以。", "yes"), ("我原则上认可这个做法，不过等明天集体讨论完再动手。", "pause"),
             ("没问题，前提是只处理第一份，第二份不在这次范围。", "limited"),
             ("这个嘛，我心里还没定，不知道怎么选。", "unknown"))

    def exchange(token, req):
        if req["mode"] == "resolve":
            return dict(actor=actor)
        assert req["mode"] == "reply_intent"
        return dict(pair, actor=actor)

    def transport(body):
        # The isolated smoke account permits only its own non-UUID DS project name.
        # Use the actual MCP routing key, keep the response intact and verify its real digest.
        body["project_id"] = "decision-service-smoke"
        del body["request_id"]
        body["request_id"] = "reply-v1-" + semantic._digest(body)
        requests.append(body)
        if records is None:
            return {}
        record = records[len(requests)-1]
        assert record["project_id"] == body["project_id"] and record["request_id"] == body["request_id"]
        result = semantic._recommendation(record, body)
        assert result["status"] == "suggested"
        # Production intentionally rejects non-UUID project bindings. Replay the validated
        # advisory label separately through the front end without forging a response.
        return {}

    with (patch.object(semantic, "CONFIG") as cfg, patch.dict(os.environ, MULTICA_AGENT_ID=actor["agent"],
            MULTICA_WORKSPACE_ID=actor["workspace"], DECISION_AGENT_TOKEN="fixture"),
            patch.object(reply_client.client, "native_identity", return_value=(actor["task"],"fixture")),
            patch.object(reply_client.client, "request", side_effect=exchange),
            patch.object(semantic.DecisionServiceREST, "evaluate", side_effect=transport)):
        cfg.read_bytes.return_value = b'{"service":"https://mcp.aojiang.online/decision-service"}'
        for i,(answer,expected) in enumerate(pairs):
            pair = dict(actor, kind="approval", question="合成语义验证，不执行任何操作。是否同意按提案整理两份练习稿？",
                        answer=answer, question_id=synthetic("q"+str(i)), answer_id=synthetic("a"+str(i)),
                        question_revision=1, answer_revision=1, intent="yes" if not i else "unclear")
            out = reply_client.classify("approval", pair["answer_id"])
            assert len(requests)==i and out["execution_authorized"] is False
            if i and records:
                advice = semantic._recommendation(records[i-1], requests[i-1])["candidate_id"]
                assert out["intent"] == "unknown"
                with patch.object(semantic, "classify", return_value=advice):
                    out = reply_client.classify("approval", pair["answer_id"])
                assert not out["execution_authorized"]
            if records is not None:
                assert out["intent"]==expected
            results.append([expected,out["intent"],out["source"]])
    return requests if records is None else results


if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin) if sys.argv[1:] == ["verify"] else None), ensure_ascii=False))
