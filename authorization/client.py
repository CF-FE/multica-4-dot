"""Pinned endpoint. The caller keeps preparation material in memory until consumption."""
from pathlib import Path
import http.client
import ssl
import os
import re
import subprocess
import protocol as p


def exchange(req, token):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_verify_locations(cafile=str(Path(__file__).with_name("cert.pem")))
    conn = http.client.HTTPSConnection("10.207.56.3", 18443, timeout=20, context=ctx)
    try:
        conn.request(
            "POST",
            "/v1/authorization",
            body=p.encode(req),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        response = conn.getresponse()
        p.require(response.status == 200, "authority unavailable")
        body = response.read(8193)
        p.require(len(body) <= 8192, "oversized response")
        return p.decode(body)
    finally:
        conn.close()


def verify(req, result):
    cfg, _ = p.parse(req)
    if req["mode"] == "receipt":
        p.require(
            result["execution"] == req["execution"]
            and result["scope"] == cfg["id"]
            and result["decision"] == cfg["decision_id"]
            and result["status"] in ("expired", "retired", "unconsumed", "registered", "unknown"),
            "wrong receipt",
        )
        return False
    actor = result["actor"]
    p.require(
        all(result[k] == cfg[k] for k in ("candidate", "action", "purpose", "policy"))
        and result["decision"] == cfg["decision_id"]
        and result["scope"] == req["scope"]
        and result["version"]
        and p.is_hash(result["version"])
        and result["mode"] == req["mode"]
        and result["references"] == req.get("references")
        and result["execution"] == req.get("execution")
        and all(actor[k] == cfg[k] for k in ("workspace", "project", "issue", "agent"))
        and actor["task"] == req["task"]
        and p.uuid(actor["user"])
        and p.uuid(result["baseline"]["epoch"])
        and p.is_hash(result["baseline"]["baseline_sha256"]),
        "authority binding mismatch",
    )
    if result["result"] == "blocked":
        return False
    p.require(
        result["reasons"] == []
        and type(result["remaining"]) is int
        and 0 <= result["remaining"] <= cfg["max_uses"],
        "invalid decision",
    )
    if req["mode"] == "prepare":
        return result["result"] == "prepared" and p.uuid(result["ticket"])
    return (
        req["mode"] == "consume"
        and result["result"] == "registered"
        and result["version"] == req["version"]
        and result["ticket"] is None
    )


def invoke(req):
    cfg, _ = p.parse(req)
    cli = os.environ["MULTICA_CLI_PATH"]
    token = os.environ["MULTICA_TOKEN"]
    p.require(
        os.environ["MULTICA_AGENT_ID"] == cfg["agent"]
        and req["task"] == os.environ["MULTICA_TASK_ID"]
        and os.path.isabs(cli)
        and os.environ.get("MULTICA_TASK_CONFIG_ROOT")
        and re.fullmatch("mat_[0-9a-f]{40}", token),
        "live task required",
    )
    card = p.decode(
        subprocess.check_output(
            [cli, "issue", "get", cfg["issue"], "--output", "json"],
            timeout=15,
            stderr=subprocess.DEVNULL,
        )
    )
    p.require(
        (
            card["id"],
            card["project_id"],
            card["workspace_id"],
            card["assignee_id"],
            card["assignee_type"],
            card["status"],
        )
        == (cfg["issue"], cfg["project"], cfg["workspace"], cfg["agent"], "agent", "in_progress"),
        "owner scope differs",
    )
    result = exchange(req, token)
    return verify(req, result), result
