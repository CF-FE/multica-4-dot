"""Bind an owner-signed selection and the original review package to the active assembly."""
import base64
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import select
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5

from production_cycle.evidence import attachment_metadata, bytes_for, instant, native_id
from production_cycle.selection import continue_signed, derivative_review, pinned_comment
from production_cycle.transport import checked_json
from role_adapter import scopes
from role_package import command
from role_record import COORDINATOR, Owner
from selection_plan import digest, encode, parse, receipt, require, selected_audio

MARK = "FANREN-ROLE-SELECTION/1 "
REVIEWERS = {"57fee1c5-429c-4f28-86a6-1194def8b3bd", "55018af7-7e18-404a-ba44-fe1a17167945"}


def owner_evidence(config, issue, read, download, current=None, draft=None, *, continuation=None):
    """Discover from the enrolled thread. Inputs cannot nominate another card, actor or file."""
    ws, owner = config["workspace_id"], config["owner"]
    p = config["episodes"][issue]
    member = p["feedback"]["author_id"]
    card = read("issue","get",issue)
    project = read("project","get",config["project_id"])
    require(card["workspace_id"] == project["workspace_id"] == ws and card["id"] == issue
            and card["project_id"] == project["id"] == config["project_id"]
            and project["lead_id"] == card["assignee_id"] == owner
            and not project.get("archived_at") and not card.get("archived_at")
            and card["status_category"] == "in_progress", "project, card or owner changed")
    notes = read("issue","comment","list",issue,"--thread",p["grant"]["id"],"--full")
    rows = {r["id"]:r for r in notes}
    require(len(rows) == len(notes), "ambiguous thread")
    _, grant = pinned_comment(ws,issue,rows,p["grant"])
    def note(r, actor, kind="agent"):
        pin = dict(id=r["id"], parent_id=native_id(r["parent_id"]), author_id=actor, author_type=kind,
                   run_id=r.get("source_task_id"), sha256=digest(r["content"].encode()))
        return pinned_comment(ws, issue, rows, pin)[0]

    candidates = [r for r in notes if r["author_id"] == member and instant(r["created_at"]) > instant(grant["created_at"])
                  and any(s.startswith(MARK) for s in r["content"].splitlines())]
    require(candidates, "no signed member selection")
    choice = max(candidates, key=lambda r:instant(r["created_at"]))
    note(choice, member, "member")
    line, = [s for s in choice["content"].splitlines() if s.startswith(MARK)]
    scope = parse(line[len(MARK):])
    later = read("issue","comment","list",issue,"--since",choice["created_at"],"--full")
    require(not any(r["id"] != choice["id"] and instant(r["created_at"]) >= instant(choice["created_at"])
                    and (r["author_id"] == member
                    or "FANREN-ROLE-REVOKE/1" in r["content"].splitlines()) for r in later),
            "later member decision; reconcile")
    triggers = [r for r in notes if r["parent_id"] == choice["id"] and r["author_id"] == COORDINATOR]
    records = [(t,r,a) for t in triggers for r in notes if r["parent_id"] == t["id"]
               and r["author_id"] == owner for a in r.get("attachments",[])
               if a.get("content_type") == "application/json" and not a["filename"].startswith("audio-index")]
    runs = read("issue","runs",issue)
    if draft is not None and not records:
        # Preview only. This placeholder can never be used to answer a commit challenge.
        live, = [t for t in runs if t["id"] == current and t["status"] == "running"]
        trigger, = [t for t in triggers if t["id"] == live["trigger_comment_id"]]
        require(len(triggers) == 1 and f"sign-role {choice['id']}" in trigger["content"].splitlines()
                and f"mention://agent/{owner})" in trigger["content"], "expected directed signing request")
        signed = dict(id=choice["id"], source_task_id=current, content=choice["content"])
        meta = dict(id=None)
        document = draft
    else:
        (trigger, signed, info), = records
        meta = attachment_metadata(note(signed, owner), signed, info["id"], "application/json")
        document = bytes_for(meta,download,1_000_000)
        require(draft is None or draft == document, "another signature exists; reconcile")
    note(trigger, COORDINATOR, "member")
    r, = [run for run in runs if run["id"] == signed["source_task_id"]]
    require(r["trigger_comment_id"] == trigger["id"] and r["agent_id"] == owner
            and r["workspace_id"] == ws and r["issue_id"] == issue
            and (r["status"] == "completed" or (current and current == r["id"] and r["status"] == "running")),
            "receipt not linked to an owner Run")
    if current:
        live, = [run for run in read("issue","runs",issue,"--active") if run["agent_id"] == owner]
        require(live["id"] == current and live["status"] == "running" and live["issue_id"] == issue
                and live["workspace_id"] == ws, "not the active owner Run")
        if continuation is not None:
            require(continuation == signed["id"] and draft is None, "wrong frozen owner signature")
            # A subsequent Run may be triggered by the conditional reply. Preserve
            # the original coordinator's explicit handoff under the signed receipt.
            handoff, = [row for row in notes if row["parent_id"] == signed["id"]
                        and row["author_id"] == COORDINATOR and "adopt-role" in row["content"]
                        and signed["id"] in row["content"]]
            note(handoff, COORDINATOR, "member")
            require(instant(signed["created_at"]) < instant(handoff["created_at"]) <= instant(live["started_at"]),
                    "coordinator handoff outside this Run")
        elif current != r["id"]:
            handoff = rows[live["trigger_comment_id"]]
            note(handoff, COORDINATOR, "member")
            require(handoff["parent_id"] == signed["id"] and "adopt-role" in handoff["content"]
                    and signed["id"] in handoff["content"], "release must follow the signed receipt")

    # Only a package from the enrolled member, in the same thread, preceding the approval.
    packages = [(r,a) for r in notes if r["author_id"] == member and instant(r["created_at"]) < instant(choice["created_at"])
                and scope["review_package_sha256"] in r["content"] for a in r.get("attachments",[])
                if a["content_type"] == "application/zip"]
    (pack_row, pack_info), = packages
    pkg = attachment_metadata(note(pack_row, member, "member"),pack_row,pack_info["id"],"application/zip")
    proof = dict(issue_id=issue, owner_id=owner, confirmation=choice["id"], owner_comment=signed["id"],
                 owner_run=r["id"], handoff=trigger["id"], owner_attachment=meta["id"],
                 package_attachment=pkg["id"], choice=scope,
                 comment_hashes={row["id"]:digest(row["content"].encode()) for row in (choice,trigger,signed,pack_row)})
    signed_data = parse(document)
    _, _, items = receipt(config,issue,scope,signed_data,choice["id"])
    legacy = p.get("reviewed_repair")
    if legacy and choice["id"] == legacy["confirmation"]:
        require("repair_review" not in signed_data, "legacy confirmation cannot change review")
        pin = legacy["review"]
    elif "repair_review" in signed_data:
        row = rows[native_id(signed_data["repair_review"])]
        pin = dict(id=row["id"], parent_id=native_id(row["parent_id"]), author_id=row["author_id"],
                   author_type="agent", run_id=row["source_task_id"], sha256=digest(row["content"].encode()))
        key, = items
        lines = [s for s in row["content"].splitlines() if s.startswith("REPAIR-REVIEW/1 ")]
        require(len(lines) == 1, "missing or ambiguous repair attestation")
        facts = parse(lines[0].split(" ",1)[1])
        require(facts == dict(
                slot=key, source_sha256=items[key]["source_sha256"], review_sha256=items[key]["sha256"],
                package_sha256=scope["review_package_sha256"], result="verified_derivation"),
                "review must attest to this exact transformation")
        proof["derivation"] = facts
    else:
        pin = None
    if pin:
        review = derivative_review(ws, issue, rows, runs, package=pack_row["id"], requester=COORDINATOR,
                                   reviewers=REVIEWERS, owner=owner, pin=pin)
        require(not meta["id"] or instant(review["created_at"]) < instant(signed["created_at"]),
                "review must precede owner signature")
        proof["repair_review"] = pin
    proof["receipt_sha256"] = digest(document)
    if "attachment" in signed_data:
        require(signed_data["attachment"] == pkg["id"], "different review attachment")
    package = bytes_for(pkg,download,32_000_000,expected_sha256=scope["review_package_sha256"])
    selected_audio(package,scope)
    return proof, document, package


def submit(bridge, issue, mode, payload, recheck, *, delegated=None):
    cmd = command(bridge,issue,assembly=mode)
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith("MULTICA_")}
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=env) as proc:
        try:
            proc.stdin.write(json.dumps(payload, separators=(",",":")).encode()+b"\n")
            proc.stdin.flush()
            require(select.select([proc.stdout], [], [], 140)[0], "Win preflight timeout; read original index")
            line = proc.stdout.readline(32768)
            require(line.endswith(b"\n"), "assembly unavailable; reconcile original")
            response = parse(line)
            if "nonce" in response:
                require(mode == "adopt-role" and re.fullmatch("[0-9a-f]{64}",response["nonce"])
                        and digest(encode(payload["proof"])) == response["proof_sha256"], "challenge rejected")
                proof = payload["proof"]
                subject = dict(resource=issue, version=response["proof_sha256"],
                               operation_id=proof["owner_comment"], issue_id=issue,
                               receipt_sha256=proof["receipt_sha256"])
                def commit(dispatch_signature, task_id):
                    run = recheck()
                    require(run == task_id, "delegated Run changed")
                    data,_ = proc.communicate(json.dumps(dict(response, run_id=run, dispatch_signature=dispatch_signature)).encode()+b"\n",timeout=150)
                    result = parse(data)
                    require(proc.returncode == 0 and result["issue_id"] == issue
                            and result["status"] == "applied" and result["receipt"] == proof["owner_comment"]
                            and result["selections"] == proof["choice"]["selections"] and result["index_sha256"],
                            "unconfirmed assembly write")
                    return result
                recheck()
                if delegated is not None:
                    return delegated("sample.adopt", subject, response["nonce"], commit)
                client = Path.home()/".config/authorization-guard/guard_writer.py"
                try:
                    guard = runpy.run_path(str(client))["run_delegated"]
                except (OSError, KeyError, ImportError) as exc:
                    raise PermissionError("Guard unavailable for internal adoption") from exc
                return guard("sample.adopt", subject, response["nonce"], commit)
            else:
                require(not proc.communicate(timeout=90)[0], "multiple responses")
            require(proc.returncode == 0 and response["issue_id"] == issue, "unconfirmed assembly write")
            return response
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise


def sign(read, proof, document):
    """Only an explicit owner invocation may publish a signature. No generated decision."""
    issue, parent = proof["issue_id"], proof["handoff"]
    key = str(uuid5(NAMESPACE_URL, f"role-sign/{issue}/{proof['confirmation']}"))
    with TemporaryDirectory() as temp:
        path = Path(temp)/"role-receipt.json"
        path.write_bytes(document)
        body = (f"负责人签认限定内部采用，原确认 {proof['confirmation']}，"
                f"回执 SHA-256 {proof['receipt_sha256']}。正式入账以装配索引为准。")
        read("issue","comment","add",issue,"--parent",parent,"--content",body,"--attachment",str(path),
             "--allow-external-file","--idempotency-key",key)


def main(root, release, mode, issue, *, continuation=None):
    if continuation is not None:
        require(mode in ("adopt-preview", "adopt-role"), "continuation cannot sign")
    config = scopes()
    profile = config["episodes"][issue]
    cli = os.environ.get("MULTICA_CLI_PATH") or "multica"
    bridge = parse((root/"audio-speed-bridge/audio-speed-bridge.json").read_bytes())
    require(bridge["owner_id"] == config["owner"] and all(bridge[k] == config[k]
            for k in ("workspace_id","project_id")), "wrong host")
    def read(*args):
        return checked_json([cli,"--workspace-id",config["workspace_id"],*args,"--output","json"])
    cache = {}
    def download(identifier):
        if identifier in cache:
            return cache[identifier]
        with TemporaryDirectory() as tmp:
            meta = checked_json([cli,"--workspace-id",config["workspace_id"],"attachment","download",
                                 identifier,"-o",tmp], timeout=90)
            path, = Path(tmp).resolve().iterdir()
            require(meta["id"] == identifier and path.resolve() == path and path.is_file()
                    and path.stat().st_size <= 32_000_000, "invalid attachment")
            cache[identifier] = path.read_bytes()
            return cache[identifier]
    if mode in ("assembly-check","assembly-plan"):
        result = subprocess.run(command(bridge,issue,assembly=mode),capture_output=True,timeout=150,check=True)
        value = parse(result.stdout)
        require(value["issue_id"] == issue and value["freeze_sha256"] == profile["freeze_sha256"], "index changed")
        print(json.dumps(value,ensure_ascii=False,indent=2))
        return
    require(mode in ("adopt-preview","adopt-role","sign-role"), "invalid selection mode")
    run = Owner(root,release,issue).run if mode != "adopt-preview" else None
    draft = None
    if mode == "sign-role":
        draft = sys.stdin.buffer.read(1_000_001)
        require(0 < len(draft) <= 1_000_000, "one owner receipt required on stdin")
    with (root/"production/.lock").open("rb") as lock:
        fcntl.flock(lock,(fcntl.LOCK_EX if run else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        def original():
            if run:
                require((root/"production/active").read_text().strip() == release.name, "release changed")
            if continuation is not None:
                return owner_evidence(config, issue, read, download, run,
                                      continuation=continuation.owner_comment)
            return owner_evidence(config,issue,read,download,run,draft)
        def recheck():
            require(original()[0] == proof and proof["owner_attachment"], "authority changed before commit")
            return run
        def send(action):
            payload = dict(proof=proof, document=base64.b64encode(document).decode(),
                           package=base64.b64encode(package).decode())
            if continuation is not None:
                return submit(bridge, issue, action, payload, recheck, delegated=continuation.delegate)
            return submit(bridge,issue,action,payload,recheck)
        proof,document,package = original()
        if continuation is not None:
            require(proof["owner_attachment"], "signature required; no automatic signing")
            continuation.verify(config, proof)
        if not proof["owner_attachment"]:
            preview = send("adopt-preview")
            require(draft and preview["status"] == "preview" and preview["receipt"] == proof["confirmation"]
                    and preview["selections"] == proof["choice"]["selections"] and original()[0] == proof,
                    "draft changed before signing")
            try:
                sign(read,proof,document)
            except (OSError,subprocess.SubprocessError,ValueError):
                if not original()[0]["owner_attachment"]:
                    raise
            proof,document,package = original()
            require(proof["owner_attachment"], "signature unknown; reconcile original")
        def inspect():
            return send("adopt-preview")
        response = continue_signed(proof,inspect,lambda: send("adopt-role")) if run else inspect()
        require(response["receipt"] == proof["owner_comment"] and
                response["selections"] == proof["choice"]["selections"], "unconfirmed selection")
        if continuation is not None:
            if run:
                actual = inspect()
                require(actual["status"] == "already_applied"
                        and all(actual[k] == response[k] for k in ("issue_id","receipt","selections","index_sha256")),
                        "unconfirmed selection readback")
            return response
        print(json.dumps(response, ensure_ascii=False))
