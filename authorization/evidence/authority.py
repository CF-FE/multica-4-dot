"""Guard signed-evidence importer. No signing keys, network listeners or caller overrides."""
import base64
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from uuid import UUID

ISSUERS = Path("/etc/multica-guard-evidence/issuers.json")
DOMAIN = b"authorization-guard/evidence/v1\n"
FIELDS = set("workspace project issue agent action purpose candidate policy level independent "
             "max_uses valid_from valid_until approver".split())
EXACT = {"logical_id", "source_id", "payload", "public_key", "confirmation"}
SCOPE = {"workspace", "approver", "action", "purpose", "policy"}
TEMPLATE = SCOPE | {"public_key", "reviewer", "max_uses", "max_valid_seconds"}
AFFIRMATIVE = frozenset(hashlib.sha256(answer.encode()).hexdigest() for answer in ("可以", "同意", "批准"))


class Rejected(ValueError):
    """Only fixed, non-sensitive diagnostics may be shown to the transport."""


def check(ok, reason="invalid_envelope"):

    if not ok:
        raise Rejected(reason)


def unique(pairs):
    result = dict(pairs)
    check(len(result) == len(pairs))
    return result


def message(doc):
    body = {k: v for k, v in doc.items() if k != "signature"}
    return DOMAIN + json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def question(payload):
    body = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    check(body.isascii())
    return "是否同意以下限定授权？\nAUTHZ-REQUEST/1 " + body


def derive(question_record, reply):
    """Unsigned input for an external authenticated issuer; never an approval."""
    prefix = "是否同意以下限定授权？\nAUTHZ-REQUEST/1 "
    text = question_record["content"]
    check(text.startswith(prefix))
    payload = json.loads(text[len(prefix):], object_pairs_hook=unique)
    check(set(payload) == FIELDS and text == question(payload))
    for item in (question_record, reply):
        require_uuid(item["id"])
        check(item["type"] == "comment" and item.get("deleted_at") is None
              and item["issue_id"] == payload["issue"] and item["revision"] == 1
              and item.get("workspace_id", payload["workspace"]) == payload["workspace"])
    check(reply["parent_id"] == question_record["id"] and reply["author_type"] == "member"
          and reply["author_id"] == payload["approver"] and not reply.get("source_task_id"))
    answer = hashlib.sha256(reply["content"].encode()).hexdigest()
    check(answer in AFFIRMATIVE, "unclear_reply")
    confirmation = dict(channel="multica", question_id=question_record["id"], reply_id=reply["id"],
                        respondent=reply["author_id"], question_revision=1, reply_revision=1,
                        question_sha256=hashlib.sha256(text.encode()).hexdigest(), reply_sha256=answer,
                        meaning="explicit_grant")
    return dict(logical_id="native_" + UUID(reply["id"]).hex, source_id=reply["id"], payload=payload,
                confirmation=confirmation, revision=1, state="active")


def require_uuid(value):
    check(isinstance(value, str))
    parsed = UUID(value)
    check(parsed.int and str(parsed) == value)


def resolve_anchor(entries, doc, start, end):
    """Select by authority and scope before checking limits or signature. Never try another key."""
    p, evidence = doc["payload"], doc["confirmation"]
    matches = []
    for entry in entries:
        check(type(entry) is dict)
        if entry.keys() == EXACT:
            original = entry["confirmation"]
            if (entry["logical_id"] == doc["logical_id"] or entry["source_id"] == doc["source_id"]
                    or (original["channel"], original["reply_id"]) == (evidence["channel"], evidence["reply_id"])):
                matches.append(entry)
            continue
        check(entry.keys() in (TEMPLATE, TEMPLATE | {"project"}))
        for field in ("workspace", "approver", "reviewer"):
            require_uuid(entry[field])
        if "project" in entry:
            require_uuid(entry["project"])
        check(entry["action"] == "qualification.register" and entry["reviewer"] != entry["approver"])
        check(type(entry["max_uses"]) is int and 0 < entry["max_uses"] < 2**31)
        check(type(entry["max_valid_seconds"]) is int and entry["max_valid_seconds"] > 0)
        if all(entry[k] == p[k] for k in SCOPE) and entry.get("project", p["project"]) == p["project"]:
            matches.append(entry)
    check(len(matches) == 1, "policy_missing_or_ambiguous")
    anchor = matches[0]
    if anchor.keys() == EXACT:
        expected = {k: doc[k] for k in EXACT - {"public_key"}}
        expected["public_key"] = anchor["public_key"]
        check(json.dumps(anchor, sort_keys=True) == json.dumps(expected, sort_keys=True))
        return anchor

    check(doc["logical_id"] == "native_" + UUID(doc["source_id"]).hex)
    check(p["level"] == 2 and p["independent"] and anchor["reviewer"] != p["agent"])
    check(evidence["channel"] == "multica" and evidence["reply_id"] == doc["source_id"])
    require_uuid(evidence["question_id"])
    check(evidence["question_revision"] == evidence["reply_revision"] == 1)
    check(evidence["question_sha256"] == hashlib.sha256(question(p).encode()).hexdigest())
    check(evidence["reply_sha256"] in AFFIRMATIVE, "unclear_reply")
    if doc["state"] == "active":
        check(start <= datetime.now(timezone.utc).replace(tzinfo=None) < end, "outside_period")
        check((end - start).total_seconds() <= anchor["max_valid_seconds"])
        check(p["max_uses"] <= anchor["max_uses"], "limit_exceeded")
    else:
        # A signed stop remains admissible after expiry. The DB checks the original immutable grant.
        check(doc["revision"] > 1)
    return anchor


def verified_import(raw, registry):
    check(len(raw) <= 16384)
    doc = json.loads(raw, object_pairs_hook=unique)
    check(type(doc) is dict and set(doc) == {"logical_id", "source_id", "revision", "state", "payload",
                                             "confirmation", "signature"})
    key = doc["logical_id"]
    check(re.fullmatch("[a-zA-Z0-9._:-]{1,128}", key))
    check(type(doc["revision"]) is int and 1 <= doc["revision"] < 2**63)
    check(doc["state"] in ("active", "paused", "revoked"))
    p = doc["payload"]
    check(type(p) is dict and set(p) == FIELDS)
    for uid in [doc["source_id"], *(p[k] for k in ("workspace", "project", "issue", "agent", "approver"))]:
        require_uuid(uid)
    check(p["approver"] != p["agent"])
    for name in ("action", "purpose"):
        check(re.fullmatch("[a-zA-Z0-9._:-]{1,128}", p[name]))
    for name in ("candidate", "policy"):
        check(re.fullmatch("[0-9a-f]{64}", p[name]))
    check(type(p["max_uses"]) is int and 0 < p["max_uses"] < 2**31)
    check(type(p["level"]) is int and p["level"] in (2, 3) and type(p["independent"]) is bool)
    start, end = (datetime.strptime(p[f], "%Y-%m-%dT%H:%M:%SZ") for f in ("valid_from", "valid_until"))
    check(start < end)
    check(all(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", p[f])
              for f in ("valid_from", "valid_until")))
    evidence = doc["confirmation"]
    check(type(evidence) is dict and set(evidence) == {
        "channel", "question_id", "reply_id", "question_revision", "reply_revision",
        "question_sha256", "reply_sha256", "respondent", "meaning"})
    check(evidence["channel"] in ("codex", "dot", "multica"))
    check(evidence["respondent"] == p["approver"] and evidence["meaning"] == "explicit_grant")
    check(evidence["question_id"] != evidence["reply_id"])
    for kind in ("question", "reply"):
        check(re.fullmatch("[a-zA-Z0-9._:-]{1,256}", evidence[kind + "_id"]))
        version = evidence[kind + "_revision"]
        check(type(version) is int and 0 < version < 2**63)
        check(re.fullmatch("[a-f0-9]{64}", evidence[kind + "_sha256"]))
    entries = json.loads(registry.read_bytes(), object_pairs_hook=unique)
    check(type(entries) is list)
    anchor = resolve_anchor(entries, doc, start, end)
    public = base64.b64decode(anchor["public_key"], validate=True)
    check(base64.b64encode(public).decode() == anchor["public_key"])
    signature = base64.b64decode(doc["signature"], validate=True)
    check(len(public) == 32 and len(signature) == 64 and base64.b64encode(signature).decode() == doc["signature"])
    data = message(doc)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "key").write_bytes(bytes.fromhex("302a300506032b6570032100") + public)
        (root / "sig").write_bytes(signature)
        (root / "msg").write_bytes(data)
        subprocess.run(["openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER",
                        "-inkey", "key", "-sigfile", "sig", "-in", "msg"], cwd=root,
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=True)
    return doc, hashlib.sha256(data).hexdigest(), anchor.get("reviewer")


def verify(raw, registry):
    doc, digest, _ = verified_import(raw, registry)
    return doc, digest


def apply(raw, registry):
    doc, digest, reviewer = verified_import(raw, registry)
    encoded = json.dumps(doc, sort_keys=True).encode().hex()
    args = f"convert_from(decode('{encoded}', 'hex'),'UTF8')::jsonb,'{digest}'"
    if reviewer:
        sql = f"SELECT guard_evidence.enroll_verified({args},'{reviewer}'::uuid);"
    else:
        sql = f"SELECT guard_evidence.accept_verified({args});"
    result = subprocess.run(["psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1"], input=sql,
                            capture_output=True, text=True, check=True, timeout=30)
    check(result.stdout.strip() in ("stored", "unchanged"))
    return result.stdout.strip()


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(16385)
        check(len(raw) <= 16384)
        if sys.argv[1:] == ["--derive"]:
            pair = json.loads(raw, object_pairs_hook=unique)
            print(json.dumps(derive(pair["question"], pair["reply"]), sort_keys=True))
        else:
            check(len(sys.argv) == 1)
            print(apply(raw, ISSUERS))
    except Rejected as error:
        sys.exit(str(error))
    except subprocess.CalledProcessError as error:
        if error.cmd[0] == "openssl":
            sys.exit("signature_invalid")
        details = str(error.stderr or "")
        for code in ("binding_conflict", "coverage_unavailable", "duplicate_source",
                     "untrusted_scope", "initial_state", "native_membership_or_assignment",
                     "missing_ambiguous_or_expired_answer", "conflict or terminal state",
                     "existing native grant", "could not obtain lock", "duplicate key"):
            if code in details:
                sys.exit(code.replace(" ", "_"))
        sys.exit("import_unknown_check_original")
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OSError, subprocess.SubprocessError):
        sys.exit("Grant rejected or import unavailable. Reconcile original ID and revision before retry.")
