"""Run with ../decision-service/.venv/bin/python -IB authorization/test_semantic_contract.py."""
import asyncio
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
from decision_service.app import create_app
from decision_service.settings import Settings

root = Path(__file__).resolve().parent
sys.path[:0] = [str(root), str(root.parent)]
import semantic


class Contract(unittest.TestCase):
    def test_project_and_replay(self):
        context = {k: str(uuid4()) for k in ("workspace", "issue", "question_id", "answer_id")}
        context.update(question_revision=1, answer_revision=1, kind="approval")
        project = str(uuid4())
        agent = str(uuid4())
        seen = []
        status = []

        def provider(body, evidence, settings):
            seen.append(body)
            return dict(status="ok", answer=dict(type="choice", choice="pause", probabilities=[]),
                        model=dict(provider="fixture", model_type="decision", model=None,
                                   reasoning_effort=None, configuration_status="unconfirmed",
                                   effort_status="not_applicable"))

        async def local(path, payload):
            self.assertEqual(path, "/v1/decisions/evaluate")
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                r = await client.post(path, json=payload, headers={"Authorization": "Bearer fixture"})
                status.append(r.status_code)
                if r.status_code == 403:
                    raise semantic.DecisionServiceError("forbidden_scope")
                self.assertEqual(r.status_code, 200, r.text)
                return r.json()

        def classify(p):
            return semantic.classify("是否按原范围登记一次？", "可以，但先不要执行", p, context)

        with TemporaryDirectory() as tmp, patch.dict(os.environ, MULTICA_WORKSPACE_ID=context["workspace"],
                MULTICA_AGENT_ID=agent, DECISION_AGENT_TOKEN="fixture"), patch.object(semantic, "CONFIG") as config, \
                patch.object(semantic.DecisionServiceREST, "_request", side_effect=lambda p,b: asyncio.run(local(p,b))):
            config.read_bytes.return_value = b'{"service":"https://mcp.aojiang.online/decision-service"}'
            cfg = Settings(db_path=Path(tmp)/"test.sqlite3", service_bank_ids=[],
                           callers={"fixture": dict(caller_scope="multica-agent-"+agent, project_ids=[project], bank_ids=[])})
            app = create_app(cfg, decide=provider)
            self.assertEqual(classify(project), "pause")
            app = create_app(cfg, decide=provider)
            self.assertEqual(classify(project), "pause")
            self.assertEqual(len(seen), 1)
            self.assertEqual(classify(str(uuid4())), "unknown")
            context["answer_revision"] += 1
            self.assertEqual(classify(project), "pause")
            self.assertEqual(len(seen), 2)
            self.assertEqual(status, [200, 200, 403, 200])


if __name__ == "__main__":
    unittest.main()
