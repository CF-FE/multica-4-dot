"""Single-host routing metadata shared by the two authenticated write gates."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import tempfile

from .observe import digest, require


def path_for(root, job_id):
    return root / "bindings" / (hashlib.sha256(job_id.encode()).hexdigest() + ".json")


def read_binding(root, job_id):
    try:
        value = json.loads(path_for(root, job_id).read_bytes())
    except FileNotFoundError:
        return None
    require(value["job_id"] == job_id, "binding_key")
    return value


@contextmanager
def locked(root):
    # Hold this lock only for local transitions. Never hold it over HTTP.
    with (root / "routing.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def change(root, previous, record):
    path = path_for(root, record["job_id"])
    with locked(root):
        current = read_binding(root, record["job_id"])
        require(current == previous, "routing_changed")
        if previous:
            require(record["generation"] == previous["generation"] + 1, "generation_changed")
            require(all(previous[k] == v for k, v in record.items() if k not in ("mode", "generation")),
                    "route_changed")
            require(record["mode"] in {"prepared": {"managed", "drain"}, "managed": {"drain"},
                                      "drain": {"returned"}, "returned": set()}[previous["mode"]], "unsafe_switch")
        else:
            require(record["generation"] == 1 and record["mode"] == "prepared", "prepare_first")
            for other in path.parent.glob("*.json"):
                saved = json.loads(other.read_bytes())
                require(saved["request_id"] != record["request_id"]
                        and (saved["project_id"], saved["approval_id"]) != (record["project_id"], record["approval_id"])
                        and (saved["issue_id"], saved["parent_id"]) != (record["issue_id"], record["parent_id"]),
                        "route_already_bound")
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as out:
            out.write(json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode())
            os.fchmod(out.fileno(), 0o644)
            out.flush()
            os.fsync(out.fileno())
        os.replace(out.name, path)
        fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    return record


def handshake(call, record, *, check_pending=True):
    query = {"job_id": record["job_id"]}
    backend = call("multica-backend", "get_t5_binding", query)
    job = call("mailbox", "get_job", query)
    receipt = {key: record[key] for key in ("job_id", "generation", "mode")}
    receipt["sha256"] = digest(record)
    require(backend.get("t5_binding") == receipt == job.get("t5_binding"), "gates_disagree")
    if check_pending:
        require(backend["unresolved"] == {"scope": 0, "unattributed": 0}, "pending_native_operation")
    require(job["job_id"] == record["job_id"] and not job["cancel_requested"]
            and job["payload_hash"] == digest(job["payload"]) == record["payload_hash"]
            and job["latest_result_version"] == 0 and job["status"] == "PERSISTED", "mailbox_changed")
