"""Common wire contract. Bindings are release inputs, never caller-selected code or URLs."""
import hashlib
import policy
import json
import re
from uuid import UUID
from pathlib import Path
from datetime import datetime


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def decode(raw):
    def unique(pairs):
        out = dict(pairs)
        require(len(pairs) == len(out), "duplicate field")
        return out

    return json.loads(raw, object_pairs_hook=unique)


def uuid(value):
    try:
        return str(UUID(value)) == value and UUID(value).int != 0
    except (ValueError, TypeError, AttributeError):
        return False


def is_hash(v):
    return isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) is not None


def bindings(path):
    result = {}
    for cfg in decode(path.read_bytes()):
        name = cfg["id"]
        require(name not in result and re.fullmatch("[a-z][a-z0-9_.-]{1,60}", name), "scope")
        require(all(uuid(cfg[k]) for k in ("workspace", "project", "issue", "agent")), "binding UUID")
        require(
            is_hash(cfg["policy"]) and is_hash(cfg["candidate"]) and type(cfg["require_lead"]) is bool,
            "policy",
        )
        require(
            type(cfg["ttl"]) is int
            and 1 <= cfg["ttl"] <= 300
            and type(cfg["max_uses"]) is int
            and cfg["max_uses"] > 0,
            "limits",
        )
        require(
            all(
                isinstance(cfg[k], str) and cfg[k]
                for k in ("action", "purpose", "decision_id", "withdrawal", "adapter")
            ),
            "action",
        )
        require(datetime.fromisoformat(cfg["valid_from"]).utcoffset() is not None, "start")
        if cfg["valid_until"] is not None:
            require(
                datetime.fromisoformat(cfg["valid_until"]) > datetime.fromisoformat(cfg["valid_from"]),
                "period",
            )
        require(
            cfg["references"] and len(set(cfg["references"])) == len(cfg["references"]) <= 8,
            "references",
        )
        require(
            cfg["revokers"]
            and (cfg["stop"] or cfg["targeted"])
            and all(re.fullmatch("[A-Za-z0-9/_.-]+", v) for v in cfg["stop"] + cfg["targeted"]),
            "markers",
        )
        if cfg.get("asset"):
            require(uuid(cfg["asset"]) and is_hash(cfg["asset_sha256"]), "asset")
        require(
            cfg["level"] in (2, 3)
            and cfg["independent"] is True
            and cfg["baseline_policy"] == "current_then_journal"
            and cfg["authorizers"]
            and all(uuid(x) for x in cfg["authorizers"]),
            "insufficient policy",
        )
        require(
            len(set(cfg["revokers"])) == len(cfg["revokers"])
            and all(
                v.partition(":")[0] in ("member", "agent") and uuid(v.partition(":")[2])
                for v in cfg["revokers"]
            ),
            "revokers",
        )
        if "quality_sources" in cfg:
            sources = cfg["quality_sources"]
            require(isinstance(sources, list) and 0 < len(sources) <= 12
                    and all(uuid(i) for i in sources) and len(set(sources)) == len(sources),
                    "invalid evidence references")
        require(type(cfg.get("purpose_unverified", False)) is bool, "invalid permission status")
        policy.route(cfg["action"], cfg)
        if "delegation_id" in cfg:
            require(cfg.get("instance_id") and uuid(cfg["delegation_id"]) and cfg["level"] == 2 and cfg["adapter"] == "external_effect"
                    and cfg.get("formal") and cfg["independent"] is True, "delegation boundary")
        if "formal" in cfg:
            record = cfg["formal"]
            require(cfg["adapter"] in ("signed_qualification", "external_effect") and cfg["anchors"] == {}
                    and set(record) == {"id","revision","sha"} and uuid(record["id"])
                    and type(record["revision"]) is int and record["revision"] > 0
                    and is_hash(record["sha"]) and uuid(cfg["approver"]) and uuid(cfg["reviewer"])
                    and cfg["valid_until"] is not None and cfg["approver"] != cfg["agent"]
                    and record["id"] not in cfg["anchors"], "formal source")
        else:
            members = [key for key, a in cfg["anchors"].items() if a[0] == "member"]
            source = cfg.get("authorization_source")
            require(cfg["adapter"] == "business_qualification" and
                    ((source is None and len(members) == 1 and "registration_proof" not in cfg)
                     or (uuid(source) and source in members and cfg["registration_proof"]["identity"] == source)),
                    "missing native source")
        require(all(c["decision_id"] != cfg["decision_id"] for c in result.values()), "duplicate grant")
        if cfg["adapter"] == "external_effect":
            check_effect(cfg)
        result[name] = cfg
    return result


def check_effect(cfg):
    ids = cfg["executions"]
    ref = cfg["review_ref"]
    require(cfg["independent"] is True and cfg["references"] == ["review"]
            and isinstance(ids,list) and ids == sorted(set(ids)) and all(uuid(x) for x in ids)
            and cfg["max_uses"] <= len(ids) and digest(encode(ids)) == cfg["candidate"]
            and set(ref) == {"id","revision","sha"} and uuid(ref["id"]) and ref["revision"] == 1
            and is_hash(ref["sha"]) and cfg["asset"] is None, "invalid effect binding")


RULES = bindings(Path(__file__).with_name("bindings.json"))


def parse(req, *, extra=None):
    require(isinstance(req, dict) and uuid(req.get("task")), "task")
    scope = req["scope"]
    cfg = RULES[scope] if extra is None else extra[scope]
    policy.route(cfg["action"], cfg)
    mode = req["mode"]
    fields = {"scope", "mode", "task"}
    if mode == "inspect":
        require(set(req) == fields, "inspect fields")
        return cfg, []
    require(uuid(req["execution"]), "execution")
    fields.add("execution")
    if cfg["adapter"] == "external_effect":
        if not cfg.get("auto_bound") or mode in ("prepare","consume"):
            check_effect(cfg)
        require(req["execution"] in cfg["executions"], "wrong operation")
        if mode == "report":
            require(set(req) == fields, "report fields")
            return cfg, []
        if mode in ("consume","prepare"):
            require(req["references"] == {"review":cfg["review_ref"]}, "wrong review")
    if mode == "receipt":
        require(set(req) == fields, "receipt fields")
        return cfg, []
    if cfg["action"] == "sample.adopt":
        require(is_hash(req.get("nonce")), "missing writer challenge")
        fields.add("nonce")
    require(
        mode in ("prepare", "consume") and set(req) == fields | {"references", "version", "ticket"},
        "mode",
    )
    require(req["version"] is None if mode == "prepare" else is_hash(req["version"]), "version")
    require(req["ticket"] is None if mode == "prepare" else uuid(req["ticket"]), "ticket")
    refs = req["references"]
    require(isinstance(refs, dict) and set(refs) == set(cfg["references"]), "references")
    ids = []
    for key in cfg["references"]:
        r = refs[key]
        require(
            set(r) == {"id", "revision", "sha"}
            and uuid(r["id"])
            and r["id"] not in cfg["anchors"]
            and type(r["revision"]) is int
            and r["revision"] > 0
            and is_hash(r["sha"]),
            "reference",
        )
        ids.append(r["id"])
    require(len(set(ids)) == len(ids), "duplicate")
    return cfg, ids
