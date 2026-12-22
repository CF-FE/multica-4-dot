"""Narrow adapter for Tencent Multica. No PAT or user-supplied destination."""
import http.client
import subprocess
from protocol import decode, require


def get(token, cfg, path, limit, *, diagnostic=False):
    conn = http.client.HTTPConnection("backend", 8080, timeout=6)
    try:
        conn.request(
            "GET", path, headers={"Authorization": "Bearer " + token, "X-Workspace-ID": cfg["workspace"]}
        )
        r = conn.getresponse()
        if r.status != 200:
            if diagnostic and r.status not in (401, 403, 404):
                if r.status in (408, 504):
                    raise TimeoutError()
                raise ConnectionError()
            return None
        raw = r.read(limit + 1)
        require(len(raw) <= limit, "oversized native response")
        return raw
    finally:
        conn.close()


def allowed(token, cfg, *, diagnostic=False):
    raw = get(token, cfg, "/api/issues/" + cfg["issue"], 2_000_000, diagnostic=diagnostic)
    if not raw:
        return False
    item = decode(raw)
    return (item.get("id"), item.get("workspace_id"), item.get("project_id")) == (
        cfg["issue"],
        cfg["workspace"],
        cfg["project"],
    )


def asset(token, cfg):
    return get(token, cfg, "/api/attachments/" + cfg["asset"] + "/download", 8388608)


def query(params):
    # Values come from the validated binding and request, never SQL identifiers or raw bearer credentials.
    script = "".join("\\set p%d %s\n" % (i, value or "none") for i, value in enumerate(params))
    args = """:'p0',:'p1'::uuid,:'p2',string_to_array(nullif(:'p3','none'),',')::uuid[]"""
    if len(params) == 2:
        script += "SELECT release_guard.context(:'p0',:'p1'::uuid);"
    elif len(params)==6 and params[-1]=="supervisor_identity":
        script += "SELECT release_guard.supervisor_identity(:'p0',:'p1'::uuid,:'p2');"
    elif len(params)==6 and params[-1]=="route_actor":
        script += "SELECT release_guard.route_actor(:'p0',:'p1'::uuid);"
    elif len(params)==6 and params[-1]=="route_check":
        script += "SELECT release_guard.route_check(:'p0',:'p1'::uuid,:'p2',:'p3'::uuid);"
    elif len(params) == 3:
        script += "SELECT release_guard.native_rules(:'p0',:'p1'::uuid,:'p2');"
    elif len(params)==6 and params[-1]=="stop_receipt":
        script += "SELECT release_guard.stop_receipt(:'p0',:'p1'::uuid,:'p2'::uuid);"
    elif len(params)==6 and params[-1]=="reply_intent":
        script += "SELECT release_guard.reply_intent(:'p0',:'p1'::uuid,:'p2'::uuid,:'p3');"
    elif len(params) == 4:
        script += f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
        WITH s AS MATERIALIZED (SELECT release_guard.snapshot({args}) AS value)
        SELECT jsonb_build_object('data',value,'at',clock_timestamp(),
               'stamp',encode(sha256(convert_to((value-'remaining')::text,'UTF8')),'hex'))
        FROM s WHERE value IS NOT NULL; COMMIT;"""
    elif len(params) == 6 and params[-1] == "report":
        script += "BEGIN READ WRITE; SELECT release_guard.report(:'p0',:'p1'::uuid,:'p2',:'p4'::uuid); COMMIT;"
    elif len(params)==6 and params[-1]=="bind_source":
        script += "BEGIN READ WRITE; SELECT release_guard.bind_source(:'p0',:'p1'::uuid,:'p2',:'p3',:'p4');COMMIT;"
    elif len(params) == 5:
        script += "SELECT release_guard.receipt(:'p0',:'p1'::uuid,:'p2',:'p4'::uuid);"
    else:
        script += f"""BEGIN ISOLATION LEVEL READ COMMITTED READ WRITE;
        SELECT release_guard.bind({args},:'p4',:'p5'::uuid,:'p6',nullif(:'p7','none')::uuid);
        COMMIT;"""
    result = subprocess.run(
        ["psql", "-XqAtw", "-v", "ON_ERROR_STOP=1"],
        input=script.encode(),
        capture_output=True,
        timeout=9,
        check=True,
    )
    return decode(result.stdout) if result.stdout.strip() else None
