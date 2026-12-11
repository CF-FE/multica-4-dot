"""No production credentials: original source database format and actual ASGI handlers."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import json
import sys

import httpx
here = Path(__file__).resolve().parent
service = here.parents[2] / "decision-service"
sys.path[:0] = [str(here), str(service/"src"), str(service/"tests")]
from decision_service.app import create_app
from decision_service.project_rules import ProjectRules
from decision_service.settings import Settings
from recover_decision import recover
from test_project_rules import rule_repo, project_config, input_snapshot
from test_service import request, provider_choice


def replay(choice, lost):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        settings = Settings(db_path=folder/"service.db",timeout_seconds=45,
                            callers={"test-token":{"caller_scope":"producer","project_ids":["p"],
                                      "bank_ids":["a"],"v2_grants":{"p":["register"]}}},
                            service_bank_ids=["a"],default_banks={"p":["a"]})
        clock = [0]
        calls = []
        def retrieve(body,banks,config):
            assert config["timeout_seconds"] == 8
            clock[0] += 46 if not clock[0] else 8
            return dict(evidence=[],banks=[dict(bank_id="a",status="failed",reason_code="hindsight_timeout")])
        def decide(*args):
            calls.append(args[2]["timeout_seconds"])
            result = provider_choice(*args)
            result["answer"]["choice"] = choice
            return result
        app = create_app(settings,retrieve=retrieve,decide=decide)
        sent = []
        def handler(req):
            data = json.loads(req.content) if req.content else None
            response = request(app,req.method,req.url.raw_path.decode(),json=data)
            if req.method=="POST":
                sent.append(req.url.path)
                if req.url.path.endswith("/recover-decision") and lost:
                    assert response.status_code==200
                    raise httpx.ReadTimeout("lost ACK")
            return httpx.Response(response.status_code,json=response.json())
        rules = ProjectRules(project_config(rule_repo(folder)),folder/"mac.db")
        reg=rules.register(input_snapshot(recall="auto",facts=dict(display_px=160,sample_px=160,
                                   sample_version="r1",recognizable=True)))["registration_id"]
        with httpx.Client(base_url="https://example.invalid",transport=httpx.MockTransport(handler)) as client, \
                patch("decision_service.app.monotonic", side_effect=lambda: clock[0]):
            assert not rules.flush(client)["errors"]
            before = rules.inspect(reg)
            assert before["status"]=="unresolved"
            def receipt():
                with rules.transaction() as db:
                    return db.execute("SELECT receipt FROM outbox WHERE site_id=? AND operation='evaluate'",(reg,)).fetchone()[0]
            original = receipt()
            if lost:
                try:
                    recover(rules,client,reg,before["decision_id"],lambda: (_ for _ in ()).throw(ValueError("withdrawn")))
                except ValueError as exc:
                    assert str(exc)=="withdrawn"
                else:
                    raise AssertionError("withdrawn grant accepted")
            for _ in range(2):
                proof = recover(rules,client,reg,before["decision_id"],lambda: None)
                assert proof["candidate_id"]==choice,proof
                assert receipt()==original and rules.inspect(reg)["recommended_candidate_id"]==choice
                assert not rules.pending()
            assert calls==[37] and sum(p.endswith("/recover-decision") for p in sent)==1
            with rules.transaction() as db:
                assert db.execute("SELECT count(*) FROM outbox WHERE operation='registration'").fetchone()[0]==3
        print("PASS",choice,"dropped_ack",lost,"model_calls",len(calls),"r1/r2 retained, r3 confirmed")


if __name__ == "__main__":
    for choice in ("revise", "adopt"):
        replay(choice,True)
        replay(choice,False)
