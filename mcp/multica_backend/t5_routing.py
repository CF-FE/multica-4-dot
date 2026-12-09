"""Read the host's routing registry under the same lock as its registrar."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
import fcntl
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import time
from urllib.parse import urlsplit

from .action_journal import ActionJournal
from .t5_reply_fence import _IDS, _ROUTE, _normalized_uuid, reply_route


_MAX_BINDINGS = 10_000  # Match the Task Mailbox job-store budget.
_RECORD_SIZE = 8192
_AUTHORITY_SIZE = 8 * 1024 * 1024
_ID = re.compile(r"[A-Za-z0-9._:-]{1,128}")
_JOB = re.compile(r"t5-[A-Za-z0-9._:-]{1,125}")
_APPROVAL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}")
_STANDARD_APPROVAL = re.compile(r"t5-standard-[0-9a-f]{64}")
_STANDARD_ACTION = "business.approval-relay"
_DELEGATED_FIELDS = {"delegation_id", "eligible_after", "active_jobs", "relay_enabled", "report_enabled"}
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FIELDS = {*_ROUTE, "schema_version", "job_id", "payload_hash", "approval_id", "mode",
           "generation", "fingerprint", "event_id", "action", "version", "endpoint"}
_PILOT_FIELDS = {*_ROUTE, "job_id", "payload_hash", "approval_id", "action", "version", "endpoint"}
_OWNER_UID = 0


class RoutingUnavailable(ValueError):
    pass


def _digest(value):
    return sha256(_canonical_json(value).encode()).hexdigest()


def _canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _file_key(job_id):
    return sha256(job_id.encode()).hexdigest() + ".json"


def _distinct_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise RoutingUnavailable("duplicate binding field")
        result[key] = value
    return result


def _short_text(value):
    return bool(0 < len(value) <= 128 and value == value.strip() and value.isprintable())


def _aware_datetime(value):
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.utcoffset() is not None else None


def _valid_origin(data):
    return (
        _JOB.fullmatch(data["job_id"]) and _SHA256.fullmatch(data["payload_hash"])
        and all(_normalized_uuid(data[key]) == data[key] for key in _IDS)
        and _APPROVAL.fullmatch(data["approval_id"])
        and re.fullmatch(r"[A-Za-z0-9._-]{1,128}", data["instance_id"])
        and data["target_type"] in ("agent", "member")
        and data["endpoint"] in ("delivered", "accepted", "result")
        and all(_short_text(data[key]) for key in ("action", "version"))
    )


@dataclass(frozen=True)
class Binding:
    data: dict

    @classmethod
    def read(cls, name, dir_fd):
        with _open(name, dir_fd=dir_fd) as fd, os.fdopen(os.dup(fd), "rb") as source:
            raw = source.read(_RECORD_SIZE + 1)
        if len(raw) > _RECORD_SIZE:
            raise RoutingUnavailable("binding too large")
        data = json.loads(raw, object_pairs_hook=_distinct_json)
        if (not isinstance(data, dict) or data.keys() != _FIELDS
                or type(data["schema_version"]) is not int or data["schema_version"] != 2
                or type(data["generation"]) is not int or not 0 < data["generation"] <= 2**63 - 1
                or any(not isinstance(data[key], str) for key in _FIELDS - {"schema_version", "generation"})
                or not _valid_origin(data) or name != _file_key(data["job_id"])
                or not _SHA256.fullmatch(data["fingerprint"]) or not _ID.fullmatch(data["event_id"])
                or data["event_id"].startswith("submitted:")
                or data["mode"] not in ("prepared", "managed", "drain", "returned")):
            raise RoutingUnavailable("invalid binding")
        return cls(data)

    @property
    def route(self):
        return reply_route(self.data)

    @property
    def is_standard(self):
        origin = self.data
        return (bool(_STANDARD_APPROVAL.fullmatch(origin["approval_id"]))
                and origin["job_id"] == "t5-" + _digest([origin["project_id"], origin["approval_id"]])
                and (origin["action"], origin["endpoint"], origin["target_type"]) ==
                (_STANDARD_ACTION, "accepted", "agent"))

    def receipt(self):
        return {**{key: self.data[key] for key in ("job_id", "generation", "mode")},
                "sha256": _digest(self.data)}

    def guards(self, arguments):
        return (reply_route(arguments) == self.route
                or _normalized_uuid(arguments.get("request_id")) == self.data["request_id"])

    def matches(self, arguments):
        if arguments.keys() != {*_ROUTE, "content"} or not isinstance(arguments["content"], str):
            return False
        expected = {key: (_normalized_uuid(arguments[key]) if key in _IDS else arguments[key]) for key in _ROUTE}
        if any(expected[key] != self.data[key] for key in _ROUTE):
            return False
        inner = {key: value for key, value in expected.items() if key not in ("instance_id", "request_id")}
        inner["content"] = arguments["content"]
        return ActionJournal.fingerprint(expected["instance_id"], "reply_issue_thread", inner) == self.data["fingerprint"]

    def allows(self, legacy, caller, arguments):
        mode = self.data["mode"]
        if mode in ("prepared", "drain"):
            return False
        if mode == "managed":
            return legacy.is_writer(caller) and self.matches(arguments)
        return (caller.principal == legacy.principal and bool(caller.oauth_client_id)
                and not legacy.is_client(caller) and self.matches(arguments))


@dataclass(frozen=True)
class StandardGrant:
    binding: Binding
    expires_at: int
    approvers: frozenset[str]
    issue_base_url: str
    eligible_after: datetime | None = None
    relay_enabled: bool = True
    report_enabled: bool = False

    @property
    def delegated(self):
        return self.eligible_after is not None

    def active(self):
        return time() < self.expires_at

    def matches_origin(self, content, parent):
        origin = self.binding.data
        # The protected binding freezes the Worker-verified Decision Service
        # receipt. Verify that it still describes the comment about to be used.
        try:
            receipt = json.loads(content.splitlines()[0], object_pairs_hook=_distinct_json)
            if (not isinstance(receipt, dict)
                    or set(receipt) != {"project_id", "request_id", "scope", "issue_ref", "decision",
                                        "approver_id", "attested_by", "reply_ref"}
                    or not all(isinstance(value, str) and value.strip() for value in receipt.values())
                    or receipt["project_id"] != origin["project_id"] or receipt["request_id"] != origin["approval_id"]
                    or receipt["issue_ref"] != f'{self.issue_base_url}/{origin["issue_id"]}#comment-{origin["parent_id"]}'
                    or receipt["decision"] not in ("approved", "declined")
                    or receipt["attested_by"] != "g8-private-approval" or receipt["approver_id"] not in self.approvers):
                return False
            marker = json.loads(receipt["scope"], object_pairs_hook=_distinct_json)
            if (not isinstance(marker, dict)
                    or set(marker) != {"job_id", "request_id", "action", "version", "endpoint", "scope"}
                    or not isinstance(marker["scope"], str) or not marker["scope"].strip()
                    or any(marker[key] != origin[key] for key in ("job_id", "action", "version", "endpoint"))
                    or marker["request_id"] != origin["approval_id"]
                    or _canonical_json(marker) != receipt["scope"]):
                return False
        except (IndexError, ValueError, RecursionError):
            return False
        registered_parent = ((parent["author_type"] == "agent" and parent["author_id"] == origin["target_id"])
                             or (parent["author_type"] == "member" and parent["author_id"] in self.approvers))
        candidates = [line for line in parent["content"].splitlines() if line.lstrip().startswith("{")
                      and ("t5-standard-" in line or _STANDARD_ACTION in line)]
        if self.delegated:
            created_at = _aware_datetime(parent["created_at"])
            if created_at is None or created_at <= self.eligible_after:
                return False
        return registered_parent and candidates == [receipt["scope"]]


def _read_standard_grant(root, binding):
    if not binding.is_standard:
        return None
    origin = binding.data
    with _open("authority.json", dir_fd=root) as fd, os.fdopen(os.dup(fd), "rb") as source:
        raw = source.read(_AUTHORITY_SIZE + 1)
    if len(raw) > _AUTHORITY_SIZE:
        raise RoutingUnavailable("authority too large")
    try:
        authority = json.loads(raw, object_pairs_hook=_distinct_json)
    except (ValueError, RecursionError):
        raise RoutingUnavailable("malformed authority") from None
    if (not isinstance(authority, dict) or set(authority) != {"schema_version", "expires_at", "projects"}
            or type(authority["schema_version"]) is not int or authority["schema_version"] != 1
            or type(authority["expires_at"]) is not int or authority["expires_at"] <= time()
            or not isinstance(authority["projects"], dict)):
        raise RoutingUnavailable("invalid or expired authority")
    project = authority["projects"].get(origin["project_id"])
    if (not isinstance(project, dict) or project.get("source") not in ("explicit", "workspace")
            or project.get("recipient") != "cloud-dot"
            or any(project.get(key) != origin[key] for key in ("instance_id", "workspace_id", "project_id"))):
        return None
    actions = project.get("actions")
    rule = actions.get(_STANDARD_ACTION) if isinstance(actions, dict) else None
    if not isinstance(rule, dict) or rule.get("endpoint") != origin["endpoint"]:
        return None
    delegated = bool(project.keys() & _DELEGATED_FIELDS)
    eligible_after = None
    relay_enabled, report_enabled = True, False
    if delegated:
        delegation_id = project.get("delegation_id")
        eligible_after = _aware_datetime(project.get("eligible_after"))
        active_jobs = project.get("active_jobs")
        relay_enabled, report_enabled = project.get("relay_enabled"), project.get("report_enabled")
        if (project["source"] != "workspace" or not isinstance(delegation_id, str)
                or not _ID.fullmatch(delegation_id) or eligible_after is None
                or eligible_after.timestamp() >= time() or not isinstance(active_jobs, list)
                or not all(isinstance(job, str) and _JOB.fullmatch(job) for job in active_jobs)
                or origin["job_id"] not in active_jobs
                or type(relay_enabled) is not bool or type(report_enabled) is not bool
                or not (relay_enabled or report_enabled)):
            return None
    approvers, base = project.get("approvers"), project.get("issue_base_url")
    if (not isinstance(approvers, list) or not approvers
            or not all(_normalized_uuid(person) == person and isinstance(person, str) for person in approvers)
            or not isinstance(base, str) or not base.isprintable() or any(ch.isspace() for ch in base)):
        raise RoutingUnavailable("invalid authority scope")
    url = urlsplit(base)
    if (url.scheme not in ("http", "https") or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment
            or (url.port is not None and url.port <= 0) or base != f"{url.scheme}://{url.netloc}{url.path}"
            or not re.fullmatch(r"/[A-Za-z0-9][A-Za-z0-9_-]*/issues", url.path)):
        raise RoutingUnavailable("invalid issue base")
    return StandardGrant(binding, authority["expires_at"], frozenset(approvers), base,
                         eligible_after, relay_enabled, report_enabled)


@contextmanager
def _open(name, *, dir_fd=None, directory=False, credential=False):
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK
    if directory:
        flags |= os.O_DIRECTORY
    fd = os.open(name, flags, dir_fd=dir_fd)
    try:
        info = os.fstat(fd)
        owners = {_OWNER_UID}
        mode_ok = not info.st_mode & 0o022 if directory else stat.S_IMODE(info.st_mode) == 0o644
        if credential:
            owners.add(os.geteuid())
            mode_ok = stat.S_IMODE(info.st_mode) in (0o400, 0o440)
        if info.st_uid not in owners or not mode_ok or (not directory and not stat.S_ISREG(info.st_mode)):
            raise RoutingUnavailable("unprotected routing path")
        yield fd
    finally:
        os.close(fd)


class T5Routing:
    def __init__(self, path, *, pilots=(), dynamic_authority=False):
        self.path = Path(path)
        if not self.path.is_absolute():
            raise RoutingUnavailable("routing directory must be absolute")
        self.dynamic_authority = dynamic_authority
        self.pilots = {}
        routes, requests, approvals = set(), set(), set()
        for record in pilots:
            if (not isinstance(record, dict) or record.keys() != _PILOT_FIELDS
                    or any(not isinstance(value, str) for value in record.values())
                    or not _valid_origin(record) or record["target_type"] != "agent"
                    or record["job_id"] in self.pilots or reply_route(record) in routes
                    or record["request_id"] in requests
                    or (record["project_id"],record["approval_id"]) in approvals):
                raise RoutingUnavailable("invalid or overlapping pilot")
            self.pilots[record["job_id"]] = dict(record)
            routes.add(reply_route(record))
            requests.add(record["request_id"])
            approvals.add((record["project_id"],record["approval_id"]))

    @classmethod
    def from_env(cls):
        value = os.getenv("MULTICA_MCP_T5_ROUTING_DIR")
        path = os.getenv("MULTICA_MCP_T5_REPLY_PILOTS")
        switch = os.getenv("MULTICA_MCP_T5_DYNAMIC_AUTHORITY", "false")
        if switch not in ("true", "false") or (switch == "true" and not value):
            raise RoutingUnavailable("dynamic authority requires a routing directory")
        dynamic = switch == "true"
        if path is None:
            return cls(value, dynamic_authority=dynamic) if value is not None else None
        if not value or not Path(path).is_absolute():
            raise RoutingUnavailable("pilot policy requires a routing directory and absolute file path")
        credentials = os.getenv("CREDENTIALS_DIRECTORY")
        path = Path(path)
        credential = credentials is not None and path.parent == Path(credentials)
        with _open(path, credential=credential) as fd, os.fdopen(os.dup(fd), "rb") as source:
            raw = source.read(_RECORD_SIZE + 1)
        if len(raw) > _RECORD_SIZE:
            raise RoutingUnavailable("pilot policy too large")
        pilots = json.loads(raw, object_pairs_hook=_distinct_json)
        if not isinstance(pilots, list):
            raise RoutingUnavailable("invalid pilot policy")
        return cls(value, pilots=pilots, dynamic_authority=dynamic)

    def is_pilot(self, binding):
        policy = self.pilots.get(binding.data["job_id"])
        return policy is not None and all(binding.data[key] == value for key, value in policy.items())

    @contextmanager
    def read(self, legacy):
        """Read bindings and the optional grant under the native call's shared lock."""
        with _open(self.path, directory=True) as root, _open("routing.lock", dir_fd=root) as lock:
            fcntl.flock(lock, fcntl.LOCK_SH)
            with _open("bindings", dir_fd=root, directory=True) as entries:
                names = os.listdir(entries)
                if len(names) > _MAX_BINDINGS:
                    raise RoutingUnavailable("too many bindings")
                records = [Binding.read(name, entries) for name in names]
            unique = (
                [record.route for record in records],
                [record.data["request_id"] for record in records],
                [record.data["event_id"] for record in records],
                [(record.data["project_id"], record.data["approval_id"]) for record in records],
            )
            if (any(len(set(group)) != len(records) for group in unique)
                    or legacy.route in unique[0] or legacy.request_id in unique[1]):
                raise RoutingUnavailable("conflicting bindings")
            yield records, partial(_read_standard_grant, root) if self.dynamic_authority else None


def pending_replies(state_dir, binding):
    """Count unresolved action claims in scope and older claims without usable scope."""
    state = Path(state_dir).resolve()
    actions = (state / "actions.sqlite3").as_uri() + "?mode=ro"
    gateway = (state / "delivery.sqlite3").as_uri() + "?mode=ro"
    unresolved = {"scope": 0, "unattributed": 0}
    with closing(sqlite3.connect(actions, uri=True)) as db:
        db.execute("ATTACH DATABASE ? AS gateway", (gateway,))
        db.execute("PRAGMA query_only=ON")
        has_scopes = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                "AND name='native_reply_request_scopes'").fetchone()
        scopes = ("LEFT JOIN native_reply_request_scopes r USING (principal, request_id)" if has_scopes else "")
        route = "r.issue_id, r.parent_id" if has_scopes else "NULL, NULL"
        rows = db.execute(f"""
            SELECT a.request_id, a.fingerprint, a.result, {route}
            FROM native_operation_requests a
            LEFT JOIN gateway.gateway_request_tools g USING (principal, request_id)
            {scopes}
            WHERE g.tool IS NULL OR g.tool = 'reply_issue_thread'
        """)
        for request_id, fingerprint, result, issue_id, parent_id in rows:
            if result is not None:
                value = json.loads(result)
                if isinstance(value, dict) and value.get("status") in ("confirmed", "rejected"):
                    continue
            if ((issue_id, parent_id) == binding.route or fingerprint == binding.data["fingerprint"]
                    or request_id == binding.data["request_id"]):
                unresolved["scope"] += 1
            elif not (_normalized_uuid(issue_id) == issue_id and issue_id
                      and _normalized_uuid(parent_id) == parent_id and parent_id):
                unresolved["unattributed"] += 1
    return unresolved
