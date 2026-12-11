"""Replay from a read-only source and native comments. The remote is an in-memory transport."""
import argparse
import json
import sqlite3
from pathlib import Path
import sys
import tempfile
from copy import deepcopy

import httpx
here = Path(__file__).resolve().parent
root = Path.home()/".config/decision-service/fanren-cover"
settings = json.loads((root/"cycle/settings.json").read_bytes())
sys.path[:0]=[str(here),str(root/settings["scripts"]),str(here.parents[2]/"decision-service/src")]
import cover_outcome as runtime
from cover_cycle import attachment
from cover_evidence import supplement
from supplement_evidence import verify
from decision_service.v2_ledger import Registration, V2Ledger

def replay(reg, witness):
    policy = json.loads((root/"cover/policy.json").read_bytes())
    cli="/usr/local/bin/multica"
    with tempfile.TemporaryDirectory() as tmp:
        dbpath=Path(tmp)/"source.sqlite3"
        store={}
        posts=[]
        def service(request):
            url=request.url
            if request.method=="GET":
                if url.path.endswith("/outcome"):
                    return httpx.Response(200,json=dict(target=target, latest_recorded_revision=0))
                return httpx.Response(403,json={})
            assert request.method=="POST"
            body=Registration.model_validate_json(request.content).model_dump()
            rev=body["revision"]
            if rev in store:
                assert all(store[rev][k]==v for k,v in body.items())
                return httpx.Response(200,json={"registration":store[rev],"duplicate":True})
            assert body["registration_id"]==reg and rev==max(store)+1
            if rev==2:
                assert url.path.endswith("/"+reg+"/cover-evidence")
                assert store[1]["decision"]["path"]=="needs_evidence"
                assert body["decision"]["selected_candidate_id"]=="revise"
            else:
                assert url.path.endswith("/registrations")
                V2Ledger._check_update(store[rev-1],body)
            store[rev]={**body,"project_id":policy["project"],"outstanding_events":[]}
            posts.append(rev)
            if rev==2:
                raise httpx.ReadTimeout("simulated ACK loss")
            return httpx.Response(200,json={"registration":store[rev],"duplicate":False})
        with httpx.Client(base_url=settings["service"], transport=httpx.MockTransport(service)) as client:
            pilot=runtime.Pilot(json.loads((root/"binding.json").read_bytes()),dbpath,
                                json.loads((root/"pilot.json").read_bytes()),client)
            # Restore only the immutable r1 inputs in an empty isolated database.
            with sqlite3.connect((root/"source.sqlite3").as_uri()+"?mode=ro",uri=True) as src:
                unit=src.execute("SELECT * FROM fanren_outcome_units WHERE id=?",(reg,)).fetchone()
                target_row=src.execute("SELECT * FROM fanren_outcome_outbox WHERE id=? AND operation='target'",(reg,)).fetchone()
                initial=src.execute("SELECT body,receipt FROM outbox WHERE site_id=? AND operation='registration' AND revision=1",(reg,)).fetchone()
                site=src.execute("SELECT input FROM sites WHERE id=?",(reg,)).fetchone()[0]
            assert pilot.rules.register(json.loads(site))["registration_id"]==reg
            with pilot.rules.transaction() as db:
                assert db.execute("SELECT body FROM outbox WHERE site_id=? AND revision=1",(reg,)).fetchone()[0]==initial[0]
                db.execute("UPDATE outbox SET receipt=?,attempted=1 WHERE site_id=? AND revision=1",(initial[1],reg))
                db.execute("INSERT INTO fanren_outcome_units VALUES (?,?,?,?)",unit)
                db.execute("INSERT INTO fanren_outcome_outbox VALUES (?,?,?,?,?)",target_row)
                prep,_,snapshot=pilot.state(db,reg)
                target=json.loads(db.execute("SELECT receipt FROM fanren_outcome_outbox WHERE id=? AND operation='target'",(reg,)).fetchone()[0])["target"]
            original=pilot.confirmed_registration(reg,1)
            store[1]={**Registration.model_validate(original).model_dump(),"project_id":policy["project"]}
            thread=object.__new__(runtime.NativeThread)
            thread.site=runtime.Site.model_validate(snapshot)
            thread.native=[cli,"--workspace-id",policy["workspace"]]
            thread.comments=thread.read_comments(thread.site.origin.parent_comment_id)
            evidence=verify(thread,prep,reg,policy,witness,lambda key:attachment(cli,key))
            print(supplement(pilot,reg,thread,evidence))
            try:
                supplement(pilot,reg,thread,evidence,True)
            except ValueError as exc:
                if "ReadTimeout" not in str(exc):raise
            else:
                raise AssertionError("missing ACK failure")
            for _ in range(2):
                print(supplement(pilot,reg,thread,evidence,True))
            assert posts==[2,3,4,5] and pilot.confirmed_registration(reg,1)==original
            assert store[5]["result"]["outcome"]==evidence["verification"]["outcome"]
            changed=deepcopy(evidence)
            changed["evidence_comment_id"]=reg
            try:
                supplement(pilot,reg,thread,changed,True)
            except ValueError as exc:
                assert "different evidence" in str(exc)
            else:
                raise AssertionError("changed evidence accepted")
            print("PASS original intact, ACK recovery, no repeat,", posts)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("registration")
    parser.add_argument("witness")
    a=parser.parse_args()
    replay(a.registration,a.witness)
