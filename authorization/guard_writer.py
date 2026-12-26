"""Import at the protected writer. Binds a frozen operation to one active native Run."""
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import sys
from uuid import UUID, NAMESPACE_URL, uuid5

ROOT = Path(__file__).resolve().parent

# One already debited take. The parent decision identifies the work, never
# substitutes for this task's native approval, active writer or review.
T001_SUBJECT = dict(
    workspace_id="e25be43b-82b6-419d-9085-bb5c5700b1af",
    project_id="be3d81b3-9bbd-4b58-98f6-6180911cea96",
    issue_id="01a2b202-a0dc-7529-97f6-ed3ebe985bdf",
    grant_id="01a2b235-4d90-75d6-baa2-983ba98563ad",
    operation_id="8de1d7bf-e68c-50f0-a4c6-b01f7c79b41f/T001_000_089/generate_voice_clone/1",
    resource="T001_000_089",
    version="c6adfe38d72f70ab3e20083d8a6a62ba5481a141a1ab463576976ba20330a003",
)
T001_EXECUTION = "d2e8b55f-2d08-535c-a14b-9b45dd60ca53"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def operation(action, subject, project_id):
    if str(UUID(project_id)) != project_id:
        raise PermissionError("invalid native project")
    if not isinstance(subject, dict) or not all(
        isinstance(subject.get(k), str) and subject[k].strip() for k in ("operation_id", "resource", "version")
    ):
        raise PermissionError("missing immutable operation identity")
    if (action == "recording.produce" and project_id == T001_SUBJECT["project_id"]
            and subject == T001_SUBJECT):
        return T001_EXECUTION
    digest = sha256(canonical([project_id, action, subject])).hexdigest()
    return str(uuid5(NAMESPACE_URL, "guard.operation/v1/" + digest))


def native_identity():
    task, token = os.getenv("MULTICA_TASK_ID"), os.getenv("MULTICA_TOKEN")
    if path := os.getenv("MULTICA_TASK_ENV_FILE"):
        if not Path(path).is_absolute():
            raise PermissionError("invalid task context")
        context = json.loads(Path(path).read_bytes())
        env = context["env"]
        if context["active"] is not True or task and task != env["MULTICA_TASK_ID"]:
            raise PermissionError("stale Run")
        task, token = env["MULTICA_TASK_ID"], env["MULTICA_TOKEN"]
    if str(UUID(task)) != task or not re.fullmatch(r"mat_[0-9a-f]{40}", token):
        raise PermissionError("native Run required")
    return task, token


def request(token, payload):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=str(ROOT / "cert.pem"))
    endpoint = json.loads((ROOT / "endpoint.json").read_bytes())
    conn = HTTPSConnection(endpoint["host"], endpoint["port"], timeout=12, context=context)
    try:
        conn.request("POST", "/v2/authorization", canonical(payload),
                     {"Authorization": "Bearer "+token, "Content-Type": "application/json"})
        response = conn.getresponse()
        # Recording discovery returns all bindings for this one actor, issue and
        # action, including history. Never treat the first page as complete.
        recording = (payload.get("mode") == "resolve" and payload.get("action") in
                     ("recording.claim", "recording.produce", "recording.rework"))
        limit = 256 * 1024 if recording else 8192
        data = response.read(limit + 1)
        if response.status in (401,403,404):
            raise PermissionError("Guard identity or scope not readable")
        if response.status != 200 or len(data)>limit:
            raise ConnectionError("Guard response unavailable")
        return json.loads(data)
    finally:
        conn.close()


def resolve(action):
    task, token = native_identity()
    result = request(token,dict(mode="resolve",task=task,action=action))
    actor = result["actor"]
    if (result["path"]!="enforced" or result["action"] != action or result["minimum"] < 2
            or actor["task"] != task or actor["agent"] != os.environ["MULTICA_AGENT_ID"]):
        raise PermissionError("unverified task")
    return actor,token,result["bindings"]


def authorize(action, execution, nonce, context, *, recheck=None):
    actor,token,rules=context
    matches = [c for c in rules if c["action"] == action and c["adapter"] == "external_effect"
               and all(c[k] == actor[k] for k in ("workspace","project","issue","agent"))
               and execution in c["executions"]]
    if len(matches) != 1:
        raise PermissionError("no unique enabled binding")
    cfg, = matches
    task=actor["task"]
    req = dict(task=task, scope=cfg["id"], execution=execution, mode="prepare",
               references={"review":cfg["review_ref"]}, version=None, ticket=None)
    if action == "sample.adopt":
        if not isinstance(nonce,str) or not re.fullmatch("[a-f0-9]{64}",nonce):
            raise PermissionError("missing native writer challenge")
        req["nonce"]=nonce
    for mode, status in (("prepare","prepared"), ("consume","committed")):
        if recheck is not None:
            recheck(cfg, execution)
        result = request(token, req)
        if not (result["mode"] == mode and result["result"] == status and result["reasons"] == []
                and result["execution"] == execution and result["scope"] == cfg["id"]
                and result["decision"] == cfg["decision_id"] and result["action"] == action
                and result["candidate"] == cfg["candidate"] and result["policy"] == cfg["policy"]
                and result["references"] == req["references"] and result["actor"]["task"] == task
                and all(result["actor"][k] == cfg[k] for k in ("workspace","project","issue","agent"))):
            raise PermissionError("action not confirmed")
        if mode == "prepare":
            if not re.fullmatch("[0-9a-f]{64}",result["version"]) or str(UUID(result["ticket"])) != result["ticket"]:
                raise PermissionError("invalid preparation")
            req.update(mode="consume",version=result["version"],ticket=result["ticket"])
        elif result["version"] != req["version"] or result["ticket"] is not None:
            raise PermissionError("invalid commit")
    return token, result.get("dispatch_signature"), dict(task=task, scope=cfg["id"], execution=execution, mode="report")


def run_protected(action, subject, effect):
    if action == "sample.adopt":
        raise PermissionError("sample adoption requires the writer challenge")
    return _execute(action, subject, None, effect)


def run_delegated(action, subject, nonce, effect):
    if action != "sample.adopt" or not nonce:
        raise PermissionError("unsupported delegated action")
    return _execute(action, subject, nonce, effect)


def run_attested(action, subject, effect, *, context=None):
    """Bind the persisted effect to original approval and independent review IDs."""
    require(action in ("artifact.freeze","cover.adopt"),"unsupported attested writer")
    return _execute(action, subject, None, effect, context=context, attested=True)


def _execute(action, subject, nonce, effect, *, context=None, attested=False, recheck=None):
    """The commit spends the attempt. A lost response or exception never retries the writer."""
    execution = "unresolved"
    try:
        if context is None:
            context = resolve(action)
        actor = context[0]
        for field in ("workspace","project","issue"):
            if subject.get(field+"_id",actor[field]) != actor[field]:
                raise PermissionError("foreign subject")
        execution = operation(action, subject, actor["project"])
        if attested:
            rule, = [r for r in context[2] if r["action"]==action and execution in r["executions"]]
            source, review = rule["authorization_source"], rule["review_ref"]["id"]
            require(valid_uuid(source) and valid_uuid(review) and rule["id"]=="native_"+UUID(source).hex,
                    "missing native approval or review")
        token, signature, report = authorize(action, execution, nonce, context, **({"recheck": recheck} if recheck else {}))
        if nonce and not signature:
            raise PermissionError("missing Guard confirmation")
    except Exception as exc:
        raise PermissionError(f"Guard blocked {action} {execution} ({type(exc).__name__}); reconcile by ID") from None
    try:
        if attested:
            value = effect(execution, source, review)
        else:
            value = effect(signature, report["task"]) if nonce else effect()
    except BaseException:
        print(f"Guard outcome unknown {execution}; reconcile before retry", file=sys.stderr)
        raise
    try:
        result = request(token, report)
        if result != {"execution":execution, "status":"writer_returned"}:
            raise ValueError("unconfirmed report")
    except Exception:
        # Preserve the original writer result. Never make a transport failure repeat the effect.
        print(f"Guard report pending {execution}; reconcile by ID", file=sys.stderr)
    return value


def require(condition, reason):
    if not condition:
        raise PermissionError(reason)


def valid_uuid(value):
    return str(UUID(value)) == value


def valid_hash(value):
    return re.fullmatch("[0-9a-f]{64}",value) is not None


def verify(req, result, cfg):
    if req["mode"] == "receipt":
        require(
            result["execution"] == req["execution"]
            and result["scope"] == cfg["id"]
            and result["decision"] == cfg["decision_id"]
            and result["status"] in ("not_registered", "expired", "retired", "unconsumed", "registered", "unknown"),
            "wrong receipt",
        )
        return False
    actor = result["actor"]
    require(
        all(result[k] == cfg[k] for k in ("candidate", "action", "purpose", "policy"))
        and result["decision"] == cfg["decision_id"]
        and result["scope"] == req["scope"]
        and result["version"]
        and valid_hash(result["version"])
        and result["mode"] == req["mode"]
        and result["references"] == req.get("references")
        and result["execution"] == req.get("execution")
        and all(actor[k] == cfg[k] for k in ("workspace", "project", "issue", "agent"))
        and actor["task"] == req["task"]
        and valid_uuid(actor["user"])
        and valid_uuid(result["baseline"]["epoch"])
        and valid_hash(result["baseline"]["baseline_sha256"]),
        "authority binding mismatch",
    )
    if result["result"] == "blocked":
        return False
    require(
        result["reasons"] == []
        and type(result["remaining"]) is int
        and 0 <= result["remaining"] <= cfg["max_uses"],
        "invalid decision",
    )
    if req["mode"] == "prepare":
        return result["result"] == "prepared" and valid_uuid(result["ticket"])
    return (
        req["mode"] == "consume"
        and result["result"] == "registered"
        and result["version"] == req["version"]
        and result["ticket"] is None
    )


def invoke(req, cfg, token):
    result = request(token, req)
    return verify(req, result, cfg), result
