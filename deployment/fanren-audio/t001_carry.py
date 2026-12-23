"""Pinned transfer of the already reported T001 claim. No new claim or debit."""
from pathlib import Path
from hashlib import sha256
import json
import role_window as w
from first_episode import canonical, digest, load, require, uuid

RUN="01a29e05-b952-7f23-8622-d37d82b1f477"
WINDOW="01a29e06-5a25-77f0-8d7b-3bf5dc961d64"
DISPATCH="01a29e06-610f-7c59-b4a4-90d160cdb05b"
SLOT="T001_000_089"
REG="8de1d7bf-e68c-50f0-a4c6-b01f7c79b41f"
CLAIM="26fc3545-3233-57d6-b6f6-716004b6a751"
PRODUCE="d2e8b55f-2d08-535c-a14b-9b45dd60ca53"
LEDGER="10b48e8359c00ea37e0c715b73e07f4b5cd3db0360ccbca890c2d8108ad65512"
PENDING="2d6b08a0d17ba71c6e9bde85238299543c8320a884aa6757cc0244d410288186"
OLD_GRANT="c0a100358f5f6e6bb91e4d588457ae3a6b7cc85d436bc15ef5eff6dc7ae35df1"
PREVIOUS=dict(run_id=RUN,window_id=WINDOW,dispatch_id=DISPATCH)
LINK=dict(PREVIOUS,claim=CLAIM,produce=PRODUCE,pending=PENDING)
KEY=dict(resource=w.RESOURCE,owner_id=w.FAILED_OWNER,issue_id=w.FIRST_ISSUE,
         slot_id=SLOT,registration_id=REG,run_id=RUN,window_id=WINDOW)


def target(coords):
    return (all(coords[k]==v for k,v in KEY.items() if k not in {"resource","window_id","run_id"})
            and uuid(coords["run_id"])!=RUN)


def verify_source(index,grants,endings,owner,doc,start):
    old=grants.get(WINDOW)
    require(owner==KEY["owner_id"] and grants.keys()-endings.keys()=={WINDOW}
            and old and old["source_run"]==RUN and not old["conflicts"] and not old.get("stopped")
            and start>=old["ends_at"] and digest(index[WINDOW]["content"].encode())==OLD_GRANT,
            "old window not exclusively held")
    original=w.payload(index[WINDOW]["content"])
    require(doc["carry"]==LINK and doc["run_id"]!=RUN and doc["status"]=="granted"
            and w.instant(doc["ends_at"])-start==w.WINDOW
            and set(doc)==set(original)|{"carry"}
            and all(doc[k]==original[k] for k in original if k not in ("starts_at","ends_at","run_id","operation_id"))
            and doc["operation_id"]==w.operation("grant",dict(doc,project_id="be3d81b3-9bbd-4b58-98f6-6180911cea96")),
            "bad transfer coordinates")


def old_grant(folder):
    import first_window as f
    orig=f._load(folder/"grant.json")
    require(digest(orig["content"].encode())==OLD_GRANT and orig["coords"]["run_id"]==RUN
            and orig==f._request(orig["coords"],"grant",w.ROOT,w.payload(orig["content"])),
            "wrong prior intent")
    return orig


def pre_transfer(folder,history,values):
    import first_window as f
    f._check_folder(folder)
    require({p.name for p in folder.iterdir()}=={"grant.json"} and
            dict(old_grant(folder)["coords"],run_id=values["run_id"])==values and target(values),
            "existing transfer or changed original")
    g,e=history[values["owner_id"]]
    require([x for a,b in history.values() for x in a.keys()-b.keys()]==[WINDOW]
            and g[WINDOW]["ends_at"]<=w.now() and not g[WINDOW].get("stopped") and not g[WINDOW]["conflicts"],
            "conflicting prior window")


def verify_dispatch(spec,rows):
    from first_cast import dispatch_fields
    expected=dispatch_fields(spec,SLOT,0,RUN,WINDOW)
    row,=[r for r in rows if r["id"]==DISPATCH]
    require(row["issue_id"]==w.FIRST_ISSUE and row["author_type"]=="agent" and row["author_id"]==w.FAILED_OWNER
            and row["source_task_id"]==RUN and row["revision"]==1 and not row.get("deleted_at")
            and row["content"]=="/note\nFANREN-ROLE-DISPATCH/1 "+json.dumps(expected,sort_keys=True),
            "prior dispatch changed")


def check_parent(receipt,current):
    require(uuid(current)!=RUN and receipt["execution"]==CLAIM and receipt["task"]==RUN
            and receipt["status"]=="writer_returned" and receipt["action"]=="recording.claim"
            and receipt["used"] and receipt["scope"]=="native_01a29cd901f47700b24cf8abd0c80326",
            "not the original reported claim")
