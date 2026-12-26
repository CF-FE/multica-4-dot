"""416 route attestation. No network listener, SSH login or runtime configuration."""
import json
from pathlib import Path
import secrets
import subprocess
import time

import qa416 as b
import state416 as st

LEAD = b.qa.PROFILE.get("lead")
DOMAIN = "fanren-audio-route-v2"
TTL = 4
# No verified maintenance transport or authorized signing identity at this release.
CHANNEL = None
need = st.need


def context(s):
    lead_run = b.qa.identifier(s.lead_run)
    need(lead_run != s.key["run"] and s.key["supervisor"] not in (LEAD,b.S["agent"],b.S["reviewer"])
         and s.origin["issue"] == st.ISSUE and s.origin["agent"] == b.S["agent"]
         and s.origin["executions"] == [s.key["execution"]]
         and s.review["reviewer"] == b.S["reviewer"] and s.review["decision"] == "passed"
         and s.review["subject_sha256"] == s.key["subject_sha256"])
    return b.digest(dict(domain=DOMAIN,policy=b.qa.POLICY,protocol=getattr(s,"protocol",None), scope=b.S, lead=LEAD, lead_run=lead_run,
                         identity=s.key, action=s.origin["action"], grant=s.origin,
                         review=s.review, binding=s.binding, claim=s.claim))


def check(s, request, now):
    need(set(request)=={"nonce","issued","context"} and request["context"]==context(s)
         and type(request["issued"]) is int
         and request["issued"] <= now < min(request["issued"]+TTL,s.key["expires"],b.qa.DEADLINE))
    b.qa.digest(request["nonce"])


def mac_result(s, request, seen):
    """Mac only. s is independently reconstructed from protected records, never the wire."""
    check(s,request,time.time())
    st.save(seen/request["nonce"],request)
    task,token = b.guard.native_identity()
    need(task==s.lead_run)
    row = b.guard.request(token,dict(mode="route_check",task=task,scope=s.origin["id"],
                                     execution=s.key["execution"]))
    a = row["actor"]
    need(a["agent"]==a["lead"]==LEAD and a["task"]==task
         and a["specialist"]==b.S["agent"] and all(a[k]==b.S[k] for k in ("workspace","project","issue"))
         and row["scope"]==s.origin["id"] and row["execution"]==s.key["execution"]
         and all(row[k]==s.origin[k] for k in ("action","candidate","purpose"))
         and row["review"]==s.review["id"] and row["review_sha"]==s.review["sha"]
         and row["status"] in ("eligible","pending","committed","writer_returned"))
    check(s,request,time.time())
    return dict(request=request,status=row["status"])


def answer(s, request, seen, key):
    result = mac_result(s,request,seen)
    # Dedicated attestation key, never an SSH login key. No process environment export.
    signature = subprocess.run(["/usr/bin/ssh-keygen","-Y","sign","-f",str(key),"-n",DOMAIN],
                          input=b.guard.canonical(result),capture_output=True,check=True,
                          timeout=2,env={}).stdout.decode("ascii")
    check(s,request,time.time())
    return dict(result=result,signature=signature)


def receive(s, root, request, started, response, verifier, allowed, pin):
    check(s,request,time.time())
    need(set(response)=={"result","signature"})
    result = response["result"]
    need(set(result)=={"request","status"} and result["request"]==request
         and result["status"] in ("eligible","pending","committed","writer_returned"))
    b.checked(allowed,pin)
    # Reserve before verification: even a failed response cannot reuse this challenge.
    path = root/(request["nonce"]+".sig")
    with path.open("xb") as f:
        f.write(response["signature"].encode("ascii"))
    subprocess.run([str(verifier),"-Y","verify","-f",str(allowed),"-I",LEAD,"-n",DOMAIN,"-s",str(path)],
                   input=b.guard.canonical(result),check=True,capture_output=True,timeout=2)
    check(s,request,time.time())
    need(0 <= time.monotonic()-started < TTL)
    return result["status"]


def exchange(s, channel):
    # Only the independent owner has write access to the private challenge directory.
    root,verifier,allowed,pin = channel
    started = time.monotonic()
    request = dict(context=context(s),nonce=secrets.token_hex(32),issued=int(time.time()))
    check(s,request,time.time())
    path = root/(request["nonce"]+".reply")
    st.save(root/(request["nonce"]+".ask"),request)
    while not path.exists():
        check(s,request,time.time())
        need(time.monotonic()-started < TTL)
        time.sleep(.025)
    return receive(s,root,request,started,st.read(path),verifier,allowed,pin)


def route(s):
    need(CHANNEL is not None)
    return CHANNEL(s)
