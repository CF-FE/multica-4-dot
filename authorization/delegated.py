"""Separate credential per attested delegate. No native, board or mirror token accepted."""
from pathlib import Path
import subprocess
import protocol as p

DIRECTORY = Path("/run/guard/delegates.json")


def decide(key, raw):
    if not p.is_hash(key) or not DIRECTORY.is_file():
        return None
    principals = p.decode(DIRECTORY.read_bytes())
    actor = principals.get(p.digest(key.encode("ascii")))
    if isinstance(actor, dict):
        return internal(actor, p.decode(raw))
    if not actor:
        return None
    p.require(isinstance(actor, str) and 1 <= len(actor) <= 160 and actor.isprintable(), "actor")
    body = p.decode(raw)
    p.require(isinstance(body, dict) and set(body) == {"request_id","revision","choice","reason"}, "fields")
    revision, reason, choice = body["revision"], body["reason"], body["choice"]
    p.require(p.uuid(body["request_id"]) and type(revision) is int and 0 < revision < 2**63
              and choice in ("approve","reject","return","escalate") and isinstance(reason, str)
              and 1 <= len(reason.strip()) <= 512 and reason.isprintable(), "invalid decision")
    # Bind all data through a hex-encoded document on stdin, without psql meta-commands.
    payload = p.encode(dict(body, actor=actor, reason=reason.strip())).hex()
    script = f"""BEGIN READ WRITE;
SELECT release_guard.decide_delegation(d->>'actor',(d->>'request_id')::uuid,
 (d->>'revision')::bigint,d->>'choice',d->>'reason')
FROM (SELECT convert_from(decode('{payload}','hex'),'UTF8')::jsonb d) t;
COMMIT;"""
    result = subprocess.run(["psql","-XqAtw","-v","ON_ERROR_STOP=1"], input=script.encode(),
                            capture_output=True, timeout=7, check=True)
    answer = p.decode(result.stdout)
    p.require(answer == dict(request_id=body["request_id"], revision=revision, status=choice)
              and type(answer["revision"]) is int, "response mismatch")
    return answer

def internal(identity, body):
    actor, project = identity["actor"], identity["project"]
    p.require(actor.startswith("oauth:") and p.uuid(actor[6:]) and p.uuid(project), "identity")
    p.require(isinstance(body, dict), "request")
    read = set(body) in ({"project_id"}, {"project_id","request_id"})
    if read:
        p.require(body["project_id"] == project and ("request_id" not in body or p.uuid(body["request_id"])), "project")
    else:
        p.require(set(body)=={"request_id","revision","choice","reason"} and p.uuid(body["request_id"])
                  and type(body["revision"]) is int and body["revision"] == 1
                  and body["choice"] in ("approve","return","escalate") and isinstance(body["reason"],str)
                  and body["reason"].isprintable() and 1<=len(body["reason"].strip())<=512, "decision")
    payload=p.encode(dict(body,actor=actor,project_id=project)).hex()
    script=f"""BEGIN READ WRITE;
SELECT release_guard.internal_signoff(d->>'actor',(d->>'project_id')::uuid,(d->>'request_id')::uuid,
 (d->>'revision')::bigint,d->>'choice',d->>'reason')
FROM (SELECT convert_from(decode('{payload}','hex'),'UTF8')::jsonb d) t;
COMMIT;"""
    result=subprocess.run(["psql","-XqAtw","-v","ON_ERROR_STOP=1"],input=script.encode(),
                          capture_output=True,timeout=7,check=True)
    return p.decode(result.stdout)
