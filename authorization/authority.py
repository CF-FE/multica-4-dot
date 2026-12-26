"""Single service, explicit bindings, domain policy plug-ins, no caller-controlled imports."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import re
import ssl
import subprocess
import base64
import sys
from datetime import datetime

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import protocol as p
import native
# The deployed domain module is supplied by the business release. No caller-selected module.
if any(rule["adapter"] == "business_qualification" for rule in p.RULES.values()):
    import business_qualification

def validate_qualification(cfg, notes, actor, when, asset):
    """Both sources require an independent completed business review."""
    native_scope = cfg.get("auto_bound") is True
    review_digest = cfg["review_digest"] if native_scope else cfg["formal"]["sha"]
    p.require(cfg["references"] == ["review"] and cfg["independent"]
              and cfg["reviewer"] != cfg["agent"] and cfg["reviewer"] in cfg["authorizers"]
              and cfg["reviewer"] != cfg["approver"] and (cfg["action"] == "qualification.register" or cfg["adapter"] == "external_effect"),
              "bad formal qualification")
    if notes:
        note = notes["review"]
        run = note["run"]
        p.require(note["author_type"] == "agent" and note["revision"] == 1
                  and note["author_id"] == run["agent_id"] == cfg["reviewer"]
                  and note["source_task_id"] == run["id"] and run["status"] == "completed"
                  and run["issue_id"] == cfg["issue"] and run["workspace_id"] == cfg["workspace"]
                  and datetime.fromisoformat(run["started_at"]) <= datetime.fromisoformat(note["created_at"])
                  <= datetime.fromisoformat(run["completed_at"]) <= datetime.fromisoformat(when)
                  and (not native_scope or datetime.fromisoformat(note["created_at"]) >= datetime.fromisoformat(cfg["approved_at"]))
                  and note["content"] == "/note\n\nQUALIFICATION-REVIEW/1 " + review_digest,
                  "missing independent signoff")


ADAPTERS = {"signed_qualification": validate_qualification, "external_effect": validate_qualification}
if "business_qualification" in sys.modules:
    ADAPTERS["business_qualification"] = business_qualification.validate


def decide(record, req, asset, *, extra=None):
    cfg, ids = p.parse(req,extra=extra)
    data = record["data"]
    actor = data["actor"]
    origin = data["origin"]
    p.require(
        origin["config"] == ({k:v for k,v in cfg.items() if k!="review_ref"} if cfg.get("auto_bound") else cfg)
        and origin["scope"] == cfg["id"]
        and all(actor[k] == cfg[k] for k in ("workspace", "project", "issue", "agent"))
        and actor["task"] == req["task"]
        and actor["visibility"] == "workspace"
        and p.uuid(actor["user"]),
        "scope",
    )
    p.require(
        p.uuid(origin["epoch"])
        and p.is_hash(origin["baseline_sha256"])
        and 0 < origin["roots"] <= origin["rows"]
        and origin["changes"] >= 0,
        "bad baseline",
    )
    reasons = set()
    if cfg.get("purpose_unverified", False) is not False:
        reasons.add("purpose_or_limit_unverified")
    now = datetime.fromisoformat(record["at"])
    if now < datetime.fromisoformat(cfg["valid_from"]) or (
        cfg["valid_until"] and now >= datetime.fromisoformat(cfg["valid_until"])
    ):
        reasons.add("outside_period")
    proof = data.get("proof") or {}
    if (cfg.get("authorization_source") and (proof.get("source_id") != cfg["authorization_source"] or proof.get("source_revision") != cfg.get("answer_revision",1))) or proof.get("valid") is not True or proof.get("logical_id") != cfg["decision_id"] or (
        proof.get("authority") != ("guard_signed" if "formal" in cfg else "multica")
    ):
        reasons.add("authority_invalid")
    if data["remaining"] <= 0:
        reasons.add("quota_exhausted")
    if data["intact"] is not True or origin["intact"] is not True:
        reasons.add("continuity_gap")
    revisions = {}
    if cfg.get("auto_bound"):
        revisions = {cfg["question"]:cfg.get("question_revision",1),
                     cfg["authorization_source"]:cfg.get("answer_revision",1)}
    expected = sorted(
        [cid, kind, author, revisions.get(cid,1), None, sha] for cid, (kind, author, sha) in cfg["anchors"].items()
    )
    if data["anchors"] != expected:
        reasons.add("anchor_changed")
    targets = set(cfg["anchors"]) | set(ids) | set(cfg.get("quality_sources", []))
    blocked = []
    for seq, cid, signals in data["signals"]:
        if any(not p.uuid(s) or s in targets for s in signals):
            reasons.add("revoked_or_ambiguous")
            if len(blocked) < 4:
                blocked.append(dict(event=seq, comment=cid))
    if cfg.get("asset") and (not data["asset"] or not asset or p.digest(asset) != cfg["asset_sha256"]):
        reasons.add("asset_unverified")
    if "clearance" in cfg["references"] and (not p.uuid(data.get("verified_source"))
            or data["verified_source"] != cfg.get("registration_proof", {}).get("verification")):
        reasons.add("independent_source_check_missing")
    if not ids:
        reasons.add("diagnostic_only")
    try:
        selected = {}
        native_rows = {n["id"]: n for n in data["notes"]}
        for key, cid in zip(cfg["references"], ids):
            n = native_rows[cid]
            ref = req["references"][key]
            p.require(
                n["deleted_at"] is None
                and p.digest(n["content"].encode()) == ref["sha"]
                and n["revision"] == ref["revision"],
                "evidence changed",
            )
            selected[key] = n
        if cfg.get("quality_sources") and "review" in selected:
            selected["review"] = dict(selected["review"], sources=data["quality_sources"])
        if "clearance" in selected:
            note = selected["clearance"]
            run = note["run"]
            expected_text = "/note\n\nAUTHZ-NO-OBJECTION/1 " + cfg["id"] + " " + origin["challenge"]
            p.require(
                note["content"] == expected_text
                and note["revision"] == 1
                and (note["author_type"], note["author_id"], run["agent_id"], run["id"])
                == ("agent", cfg["agent"], cfg["agent"], note["source_task_id"])
                and run["id"] == req["task"] and run["status"] == "running",
                "unconfirmed objections",
            )
        if ids:
            p.policy.independent(cfg, selected)
        if "asset_unverified" not in reasons:
            ADAPTERS[cfg["adapter"]](cfg, selected, actor, record["at"], asset)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        reasons.add("invalid_evidence_or_clearance")
    version = p.digest(
        p.encode(
            [
                {k: v for k, v in data.items() if k != "remaining"},
                req.get("references"),
                req.get("execution"),
                req.get("nonce"),
            ]
        )
    )
    if req["mode"] == "consume" and version != req["version"]:
        reasons.add("version_changed")
    return dict(
        scope=cfg["id"],
        actor={k:v for k,v in actor.items() if k!='membership_generation'},
        mode=req["mode"],
        version=version,
        action=cfg["action"],
        purpose=cfg["purpose"],
        candidate=cfg["candidate"],
        references=req.get("references"),
        decision=cfg["decision_id"],
        execution=req.get("execution"),
        policy=cfg["policy"],
        ticket=None,
        baseline={
            k: origin[k]
            for k in ("epoch", "baseline_sha256", "started", "rows", "roots", "changes", "challenge")
        },
        blocking=blocked,
        authority=proof.get("authority"),
        source_revision=proof.get("source_revision"),
        asset_verified=bool(cfg.get("asset")) and not reasons.intersection({"asset_unverified","invalid_evidence_or_clearance"}),
        signals=len(data["signals"]),
        reasons=sorted(reasons),
        retryable=False,
        level=cfg["level"],
        remaining=data["remaining"],
        result="blocked" if reasons else "pending",
    )


T001_WRITER = "956acca2-b8a6-4c52-92fa-3718de77abb7"
T001_UNTIL = "2027-01-03T03:41:00Z"


def check_first_take(cfg, execution):
    """Keep history readable. Only the exact replacement may spend the one take."""
    from guard_writer import T001_EXECUTION, T001_SUBJECT as take
    if execution == "26fc3545-3233-57d6-b6f6-716004b6a751":
        raise ValueError("first take already claimed")
    if execution != T001_EXECUTION:
        if cfg["project"] == take["project_id"] and cfg["action"] in ("recording.claim", "recording.produce"):
            # Slot labels repeat between episodes. Follow the debit or the frozen
            # input across tasks, without blocking an unrelated episode's T001.
            registration = take["operation_id"].split("/", 1)[0]
            for s in cfg.get("subjects", []):
                if (s["operation_id"].split("/", 1)[0] == registration
                        or s["version"] in (take["version"], "6aa647bd4a5ea2868f2fb057d8ff8ac0c6e63647d9e8cb5d0df633f689ec54d7")
                        or (cfg["issue"] == take["issue_id"] and s["resource"] == take["resource"])):
                    raise ValueError("first take must use its original execution")
        return
    p.require(cfg.get("auto_bound") is True and cfg["action"] == "recording.produce"
              and cfg["agent"] == T001_WRITER
              and all(cfg[k] == take[k+"_id"] for k in ("workspace", "project", "issue"))
              and cfg["purpose"] == "episode_first_take" and cfg["max_uses"] == 1
              and cfg["subjects"] == [take] and cfg["executions"] == [execution]
              and cfg["valid_until"] and cfg["valid_until"] <= T001_UNTIL,
              "wrong first take binding")


def enrolled(token, task, scope, action=None):
    p.require(p.uuid(task) and (scope=="*" or re.fullmatch("native_[0-9a-f]{32}",scope)), "bad lookup")
    rows = native.query([p.digest(token.encode("ascii")),task,scope])
    found = {}
    for cfg in rows:
        if action and cfg["action"]!=action:
            continue
        key = cfg["id"]
        p.require(cfg["auto_bound"] is True and key == "native_"+cfg["authorization_source"].replace("-","")
                  and cfg["decision_id"]==key and key not in p.RULES and key not in found
                  and cfg["adapter"] in ("signed_qualification","external_effect") and cfg["independent"] is True
                  and cfg["references"]==["review"] and cfg["level"]==p.policy.minimum(cfg["action"]), "unexpected enrollment")
        p.policy.route(cfg["action"], cfg)
        if cfg["adapter"]=="external_effect":
            from guard_writer import operation
            subjects = cfg["subjects"]
            p.require(all(all(s.get(k+"_id",cfg[k])==cfg[k] for k in ("workspace","project","issue"))
                          for s in subjects) and
                      sorted(operation(cfg["action"],s,cfg["project"]) for s in subjects)==cfg["executions"],
                      "wrong native operations")
        found[key] = cfg
    return found


def resolve(req, token):
    p.require(set(req) == {"mode","task","action"} and p.uuid(req["task"]), "invalid context")
    action = req["action"]
    spec = p.policy.ACTIONS[action]
    actor = native.query([p.digest(token.encode("ascii")),req["task"]])
    if not actor or actor["task"] != req["task"] or not native.allowed(token,actor):
        return None
    matching = [c for c in p.RULES.values() if c["action"] == action
                and all(c[k] == actor[k] for k in ("workspace","project","agent","issue"))]
    if action == "qualification.register" or spec.adapter=="external_effect":
        matching.extend(enrolled(token,req["task"],"*",action).values())
    # Only return operation coordinates to the verified task. The ledger remains authoritative.
    keys = ("id","action","level","executions","review_ref","adapter","candidate","policy",
            "decision_id","agent","workspace","project","issue","purpose","max_uses")
    if action in ("artifact.freeze","cover.adopt"):
        keys += ("authorization_source",)
    return dict(actor=actor, action=action, minimum=spec.level,
                path="native" if spec.level < 2 else "enforced",
                bindings=[{k:c[k] for k in keys if k in c} for c in matching])


SOURCE_MODES = frozenset({"bind_source", "reply_intent", "stop_receipt", "route_check"})


def source_request(req):
    if req.get("mode")=="route_check":
        p.require(set(req)=={"mode","task","scope","execution"} and p.uuid(req["task"])
                  and p.uuid(req["execution"]) and re.fullmatch("native_[0-9a-f]{32}",req["scope"]), "invalid route")
        return
    if req.get("mode")=="stop_receipt":
        p.require(set(req)=={"mode","task","answer_id"} and p.uuid(req["task"]) and p.uuid(req["answer_id"]), "bad stop query")
        return
    if req.get("mode")=="reply_intent":
        p.require(set(req)=={"mode","task","answer_id","kind"} and p.uuid(req["task"]) and p.uuid(req["answer_id"])
                  and req["kind"] in ("approval","choice","adoption","feedback","stop","continuation"), "bad reply request")
        return
    p.require(set(req)=={"mode","task","action","purpose","candidate"} and p.uuid(req.get("task"))
              and req["action"] in p.policy.ACTIONS and p.policy.ACTIONS[req["action"]].adapter in ("signed_qualification","external_effect") and p.is_hash(req["candidate"])
              and re.fullmatch("[a-zA-Z0-9._-]{1,128}",req["purpose"]), "bad source request")


def supervisor_request(req):
    p.require(set(req)=={"mode","task","nonce","role"} and req["mode"]=="supervisor_identity"
              and p.uuid(req["task"]) and p.is_hash(req["nonce"])
              and req["role"] in ("writer","reader"), "invalid supervisor request")


def supervisor_identity(req, token):
    # Identity proof only. The service owns and consumes the nonce, and
    # independently verifies the operation, dispatch, stop state and budget.
    supervisor_request(req)
    row = native.query([p.digest(token.encode("ascii")), req["task"], req["role"],
                        "none", "none", "supervisor_identity"])
    if not row or row["role"] != req["role"] or row["task"] != req["task"] or not native.allowed(token,row):
        return None
    fields = [row[k] for k in ("workspace","project","issue","agent","runtime","task")]
    from time import time
    expires = row["expires"]
    if not all(map(p.uuid, fields)) or type(expires) is not int or not time() < expires <= time()+60:
        return None
    message = "\n".join(["multica.supervisor.identity/v1",req["nonce"],*fields,row["role"],str(expires)])
    signed = subprocess.run(["/usr/bin/openssl","dgst","-sha256","-sign","/run/guard/dispatch.key"],
                            input=message.encode(), capture_output=True, check=True, timeout=3)
    return dict(message=message, signature=base64.b64encode(signed.stdout).decode("ascii"))


def authorize(req, token):
    if req.get("mode") == "supervisor_identity":
        return supervisor_identity(req,token)
    if req.get("mode") in SOURCE_MODES:
        source_request(req)
        context = [p.digest(token.encode("ascii")), req["task"]]
        if req["mode"]=="route_check":
            row = native.query(context+[req["scope"],req["execution"],"none","route_check"])
            return row if row and native.allowed(token,row["actor"]) else None
        actor = native.query(context)
        if not actor and req["mode"]=="reply_intent" and req["kind"] in ("choice","feedback","continuation"):
            actor = native.query(context+["none","none","none","route_actor"])
        if not actor or not native.allowed(token,actor):
            return None
        if req["mode"]=="stop_receipt":
            return native.query(context+[req["answer_id"],"none","none","stop_receipt"])
        if req["mode"]=="reply_intent":
            pair = native.query(context+[req["answer_id"],req["kind"],"none","reply_intent"])
            if not pair or any(pair[k]!=actor[k] for k in ("workspace","project","issue")):
                return None
            return dict(pair, actor=actor)
        return native.query(context+[req["candidate"],req["purpose"],req["action"],"bind_source"])
    if req.get("mode") == "resolve":
        return resolve(req,token)
    extra = None
    if req["scope"] not in p.RULES:
        extra = enrolled(token,req["task"],req["scope"])
        if req["scope"] not in extra:
            return None
    cfg, ids = p.parse(req, extra=extra)
    if req["mode"] in ("prepare", "consume"):
        check_first_take(cfg, req["execution"])
    if not native.allowed(token, cfg):
        return None
    args = [p.digest(token.encode("ascii")), req["task"], cfg["id"], ",".join(ids)]
    if req["mode"] == "report":
        return native.query(args + [req["execution"], "report"])
    if req["mode"] == "receipt":
        receipt = native.query(args + [req["execution"]])
        if receipt and receipt["action"] == cfg["action"] and receipt["decision"] == cfg["decision_id"]:
            return receipt
        return None
    record = native.query(args)
    if not record:
        return None
    material = native.asset(token, cfg) if cfg.get("asset") else None
    answer = decide(record, req, material, extra=extra)
    if answer["result"] == "pending":
        p.require(p.is_hash(record["stamp"]), "bad server stamp")
        bound = native.query(
            args + [record["stamp"], req["execution"], answer["version"], req["ticket"]]
        )
        if not bound or bound["execution"] != req["execution"]:
            answer.update(result="blocked", reasons=["changed_expired_used_or_no_quota"])
        elif req["mode"] == "prepare":
            p.require(p.uuid(bound["secret"]), "unissued")
            answer.update(result="prepared", ticket=bound["secret"], remaining=bound["remaining"])
        else:
            p.require(bound["secret"] is None, "unconfirmed")
            status = "committed" if cfg["adapter"] == "external_effect" else "registered"
            answer.update(result=status, remaining=bound["remaining"])
            if cfg["action"] == "sample.adopt":
                # Only attest an already committed intent. The Windows process owns the nonce.
                message = "\n".join(("guard.dispatch/v1",req["nonce"],req["task"],req["execution"]))
                signed = subprocess.run(["/usr/bin/openssl","dgst","-sha256","-sign","/run/guard/dispatch.key"],
                                        input=message.encode(),capture_output=True,check=True,timeout=3)
                answer["dispatch_signature"] = base64.b64encode(signed.stdout).decode("ascii")
    return answer


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, result=None):
        body = p.encode(
            result
            or {
                "result": "blocked",
                "reasons": [
                    {400: "invalid_request", 403: "denied_or_unknown", 503: "unavailable"}.get(
                        status, "blocked"
                    )
                ],
                "retryable": False,
            }
        )
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            if self.path not in ("/v2/authorization", "/v2/authorization/delegation", "/v1/authorization/read", "/v1/authorization/reference") or "Transfer-Encoding" in self.headers:
                return self.reply(400)
            (length,) = self.headers.get_all("Content-Length", [])
            (auth,) = self.headers.get_all("Authorization", [])
            token = auth.removeprefix("Bearer ")
            if self.path.endswith("/delegation"):
                if not auth.startswith("Bearer ") or not 1 <= int(length) <= 8192:
                    return self.reply(403)
                import delegated
                try:
                    result = delegated.decide(token, self.rfile.read(int(length)))
                except subprocess.CalledProcessError as exc:
                    return self.reply(409 if exc.returncode == 3 else 503)
                except (OSError, subprocess.TimeoutExpired):
                    return self.reply(503)
                return self.reply(200, result) if result else self.reply(403)
            if self.path.endswith(("/read", "/reference")):
                if not auth.startswith("Bearer ") or not 1 <= int(length) <= 2048:
                    return self.reply(403)
                try:
                    if self.path.endswith("/reference"):
                        import reference
                        result = reference.snapshot(token, p.decode(self.rfile.read(int(length))))
                        return self.reply(200, result) if result else self.reply(403)
                    import read_api
                    result = read_api.read(token, self.rfile.read(int(length)))
                except Exception as exc:
                    if self.path.endswith("/reference"):
                        return self.reply(503)
                    trace = self.headers.get("X-Guard-Trace", "")
                    trace = trace if re.fullmatch("[a-f0-9]{32}", trace) else "absent"
                    status = read_api.failure_status(exc)
                    print("guard_read trace=%s status=%d kind=%s" % (trace, status, type(exc).__name__),
                          file=sys.stderr, flush=True)
                    return self.reply(status)
                return self.reply(200, result) if result else self.reply(403)
            if not auth.startswith("Bearer ") or not re.fullmatch(r"mat_[0-9a-f]{40}", token):
                return self.reply(403)
            if not 1 <= int(length) <= 2048:
                return self.reply(400)
            req = p.decode(self.rfile.read(int(length)))
            if not isinstance(req,dict):
                return self.reply(400)
            if req.get("mode") == "supervisor_identity":
                supervisor_request(req)
            elif req.get("mode") in SOURCE_MODES:
                source_request(req)
            elif req.get("mode") == "resolve":
                if set(req)!={"mode","task","action"} or not p.uuid(req.get("task")) or req.get("action") not in p.policy.ACTIONS:
                    return self.reply(400)
            elif req.get("scope") in p.RULES:
                p.parse(req)
            elif not p.uuid(req.get("task")) or not re.fullmatch("native_[0-9a-f]{32}",req.get("scope","")):
                return self.reply(400)
            else:
                # Validate the wire shape before doing any task-scoped lookup.
                if req.get("mode")=="report":
                    p.require(set(req)=={"mode","task","scope","execution"} and p.uuid(req["execution"]), "report")
                else:
                    shape = dict(action="qualification.register",level=2,adapter="signed_qualification",
                                 anchors={}, references=["review"])
                    fields = dict(req)
                    if "nonce" in fields:
                        p.require(req.get("mode") in ("prepare","consume") and p.is_hash(fields.pop("nonce")), "nonce")
                    p.parse(fields,extra={req["scope"]:shape})
        except (ValueError, TypeError, KeyError, RecursionError):
            return self.reply(400)
        try:
            answer = authorize(req, token)
            if answer is None:
                return self.reply(403)
        except Exception as exc:
            print("guard unavailable:", type(exc).__name__, file=sys.stderr, flush=True)
            return self.reply(503)
        self.reply(200, answer)


class Server(HTTPServer):
    def get_request(self):
        sock, addr = super().get_request()
        sock.settimeout(6)
        try:
            return self.context.wrap_socket(sock, server_side=True), addr
        except BaseException:
            sock.close()
            raise


if __name__ == "__main__":
    if any(v["adapter"] not in ADAPTERS for v in p.RULES.values()):
        raise RuntimeError("policy changed")
    server = Server(("0.0.0.0", 8443), Handler)
    server.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.context.load_cert_chain("/run/guard/cert.pem", "/run/guard/key.pem")
    server.serve_forever()
