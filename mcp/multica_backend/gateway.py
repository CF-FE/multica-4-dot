"""Dot's typed business operations over a fixed directory of enrolled Multica instances."""

from copy import deepcopy
from dataclasses import asdict, dataclass
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

from jsonschema import Draft202012Validator, FormatChecker

from .action_journal import ActionConflict
from .delivery import DeliveryLedger, DispatchCommand, HistoricalIssueUnverified, NewIssue, RequestConflict, UnverifiedIssue
from .mailbox import Mailbox, MailboxError
from .multica_api import MulticaAPI, MulticaAPIError, _parse_origin
from .native_dispatch import MulticaDispatch
from .native_http import NativeHTTP
from .native_operations import DOC_NATIVE_TOOLS, NativeOperations, NativeOperationError, OPERATION_TOOLS
from .t5_routing import Binding, StandardGrant
from http.client import HTTPException
from . import authorization_read as guard_read
from .wakeup_read import WAKEUP_READ_TOOLS, read_wakeup
from .wakeup_write import FOCUS, WRITE as WAKEUP_WRITES, dispatch_with_gate, write_wakeup


class GatewayError(ValueError):
    """Machine-readable gateway error, without native content or credential material."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _text(limit=256):
    return {"type": "string", "minLength": 1, "maxLength": limit}


_ID = {**_text(36), "pattern": "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"}
_SCOPE = {"instance_id": _text(), "workspace_id": _ID, "project_id": _ID}
_REQUEST = {"request_id": _text()}


def _schema(fields, *required):
    return {"type": "object", "properties": fields, "required": list(required), "additionalProperties": False}


def _tool(name, description, schema, *, read=True):
    return {"name": name, "description": description, "readOnly": read, "inputSchema": schema}


_NEW = {"title": _text(512), "status": _text(128), "description": {"type": "string", "maxLength": 32768}}
_MAIL = _schema({"job_id": _text(), "payload_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"}},
                "job_id", "payload_hash")
_DISPATCH = _schema({**_SCOPE, **_REQUEST, "new_issue": _schema(_NEW, "title", "status"),
                     "original_issue_id": _ID, "mailbox": _MAIL}, *_SCOPE, "request_id")
_DISPATCH["oneOf"] = [{"required": ["new_issue"]}, {"required": ["original_issue_id"]}]
_RECEIPT = {**_SCOPE, **_REQUEST}
TOOL_CATALOG = [
    _tool("list_instances", "List enrolled instances and workspaces accessible to this Dot identity.", _schema({})),
    _tool("list_docs_workspaces", "Find the native workspaces visible to this instance's Docs account.",
          _schema({"instance_id": _text()}, "instance_id")),
    _tool("get_project", "Read one native project within its verified workspace.", _schema(_SCOPE, *_SCOPE)),
    _tool("get_issue", "Read an Issue in its verified project. Set include_checklist=true to read its "
          "structured coordination checklist and readiness. Checklist status is present, missing, or invalid.",
          _schema({**_SCOPE, "issue_id": _ID, "include_checklist": {"type": "boolean"}}, *_SCOPE, "issue_id")),
    _tool("list_issue_runs", "List the visible native Runs of one Issue.", _schema({**_SCOPE, "issue_id": _ID}, *_SCOPE, "issue_id")),
    _tool("get_run", "Read a specific Run of a verified Issue.", _schema({**_SCOPE, "issue_id": _ID, "run_id": _ID}, *_SCOPE, "issue_id", "run_id")),
    _tool("dispatch_issue", "Create and assign a project Issue with a one-item checklist when none is supplied, "
          "or link an existing Issue without starting it. Reuse the original request ID on retry.", _DISPATCH, read=False),
    _tool("get_dispatch", "Look up the authenticated caller's dispatch receipt.", _schema(_RECEIPT, *_RECEIPT)),
    _tool("get_dispatch_acceptance", "Read the coordinator's native acceptance and independent Run startup evidence for the original Mailbox dispatch.",
          _schema({**_RECEIPT, "job_id": _text()}, *_RECEIPT, "job_id")),
    _tool("get_dispatch_result", "Read a linked Mailbox result version and its read acknowledgement.", _schema({**_RECEIPT, "version": {"type":"integer", "minimum":1}}, *_RECEIPT, "version")),
]

_CARD = {**_SCOPE, "issue_id": _ID}
_RULE = {**_CARD, "wakeup_id": _ID}
_CHANGE = {**_RULE, "request_id": _ID, "expected_revision": {"type": "integer", "minimum": 1}}
_FOCUS = {"type": "string", "enum": sorted(FOCUS)}
_PLAN = _schema({"kind": {"type": "string", "enum": ["at", "task_terminal", "every"]},
                 "at": _text(50), "task_id": _ID,
                 "events": {"type": "array", "items": {"type": "string",
                            "enum": ["task.completed", "task.failed", "task.cancelled"]},
                            "minItems": 1, "maxItems": 3, "uniqueItems": True},
                 "expires_in_seconds": {"type": "integer", "minimum": 60, "maximum": 31536000},
                 "interval_seconds": {"type": "integer", "minimum": 900, "maximum": 31536000},
                 "max_fires": {"type": "integer", "minimum": 1, "maximum": 4}}, "kind")
_CREATE = {**_CARD, "request_id": _ID, "parent_id": _ID, "plan": _PLAN, "focus": _FOCUS}
TOOL_CATALOG += [
    _tool("list_issue_wakeups", "Read visible native reminders, pending status, next fire and coverage. Check existing Runs too.", _schema(_CARD, *_CARD)),
    _tool("get_issue_wakeup", "Inspect one scoped reminder. Inactive alone does not prove no pending Run.", _schema(_RULE, *_RULE)),
    _tool("list_issue_wakeup_runs", "Read at most 10 direct wakeup Runs. Check last_run_id separately for merged work.", _schema(_RULE, *_RULE)),
    _tool("create_issue_wakeup", "Schedule one coordinator check on the source comment. Plan: at with RFC3339 at; task_terminal with task_id and events; or separately authorized every with interval_seconds and max_fires. Reuse request_id on uncertainty.", _schema(_CREATE, *_CREATE), read=False),
    _tool("update_issue_wakeup", "Change only the review focus of an armed cloud rule. No reset or rearm.", _schema({**_CHANGE, "focus": _FOCUS}, *_CHANGE, "focus"), read=False),
    _tool("disable_issue_wakeup", "Stop an owned cloud rule. Already dispatched Runs require separate reconciliation.", _schema(_CHANGE, *_CHANGE), read=False),
    _tool("trigger_issue_wakeup", "Advance a still-unused cloud one-shot timer more than three minutes away. On uncertainty reconcile only with the original request_id.", _schema(_CHANGE, *_CHANGE), read=False),
]

# Native operation schemas own their arguments. The gateway owns instance selection.
for _entry in OPERATION_TOOLS:
    _operation = deepcopy(_entry)
    _inputs = _operation["inputSchema"]
    _inputs["properties"]["instance_id"] = _text()
    if "instance_id" not in _inputs["required"]:
        _inputs["required"].append("instance_id")
    TOOL_CATALOG.append(_operation)
for _name, _desc in guard_read.DESCRIPTIONS.items():
    _fields = {**_SCOPE, "issue_id": _ID}
    _required = list(_SCOPE)
    if _name.startswith("list_"):
        _fields.update(level={"enum": ["L0", "L1", "L2", "L3"]}, action=_text(), status=_text(),
                       since={**_text(), "format": "date-time"}, until={**_text(), "format": "date-time"},
                       limit={"type": "integer", "minimum": 1, "maximum": 100}, after=_text())
    else:
        _fields["scope"] = _text()
        if _name == "get_authorization_receipt":
            _fields["execution_id"] = _ID
        if _name == "check_authorization":
            _fields["action"] = _text()
        _required = list(_fields)
    TOOL_CATALOG.append(_tool(_name, _desc, _schema(_fields, *_required)))

_TOOLS = {tool["name"]: tool for tool in TOOL_CATALOG}
if len(_TOOLS) != len(TOOL_CATALOG):
    raise RuntimeError("duplicate MCP tool name")
_VALIDATORS = {name: Draft202012Validator(tool["inputSchema"], format_checker=FormatChecker())
               for name, tool in _TOOLS.items()}


@dataclass(frozen=True)
class Workspace:
    coordinator_id: str
    correlation_property_id: str | None
    mailbox_recipient: str | None
    mailbox_property_id: str | None = None
    legacy_mailbox_property_id: str | None = None
    audit_thread_projects: frozenset[str] = frozenset()
    periodic_wakeup_projects: frozenset[str] = frozenset()


@dataclass(frozen=True, repr=False)
class Instance:
    origin: str
    expected_user_id: str
    token: str
    allow_private_http: bool
    principals: frozenset[str]
    workspaces: dict[str, Workspace]
    enabled_writes: frozenset[str]


def _names(values, field):
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError(f"invalid {field}")
    return frozenset(values)


def _instance(config):
    private_http = config.get("allow_private_http", False)
    if type(private_http) is not bool:
        raise ValueError("invalid allow_private_http")
    _parse_origin(config["origin"], private_http)
    env, credential = config.get("pat_env"), config.get("pat_credential")
    if bool(env) == bool(credential):
        raise ValueError("configure one PAT source per instance")
    if credential:
        if Path(credential).name != credential or credential in {".", ".."}:
            raise ValueError("invalid credential name")
        token = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / credential).read_text().strip()
    else:
        token = os.environ[env]
    if not token or any(not 33 <= ord(c) <= 126 for c in token):
        raise ValueError("invalid instance credential")
    workspaces = {}
    for key, ws in config["workspaces"].items():
        prop = ws.get("correlation_property_id")
        mail_prop = ws.get("mailbox_property_id")
        legacy_prop = ws.get("legacy_mailbox_property_id")
        workspaces[str(UUID(key))] = Workspace(str(UUID(ws["coordinator_id"])),
                                               str(UUID(prop)) if prop else None,
                                               ws.get("mailbox_recipient"),
                                               str(UUID(mail_prop)) if mail_prop else None,
                                               str(UUID(legacy_prop)) if legacy_prop else None,
                                               frozenset(str(UUID(value)) for value in _names(
                                                   ws.get("audit_thread_projects", []), "audit_thread_projects"
                                               )), frozenset(str(UUID(value)) for value in _names(
                                                   ws.get("periodic_wakeup_projects", []), "periodic_wakeup_projects"
                                               )))
    writes = _names(config.get("enabled_writes", []), "enabled_writes")
    if any(name not in _TOOLS or _TOOLS[name]["readOnly"] for name in writes):
        raise ValueError("unrecognized write capability")
    return Instance(config["origin"], str(UUID(config["expected_user_id"])), token, private_http,
                    _names(config["principals"], "principals"), workspaces, writes)


class Gateway:
    def __init__(self, instances: dict[str, Instance], state_dir: Path):
        self.instances = instances
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.ledger = DeliveryLedger(self.state_dir / "delivery.sqlite3")
        with closing(sqlite3.connect(self.ledger.path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS gateway_request_tools (
                principal TEXT NOT NULL, request_id TEXT NOT NULL, tool TEXT NOT NULL,
                PRIMARY KEY(principal, request_id))""")

    @classmethod
    def from_env(cls):
        records = json.loads(Path(os.environ["MULTICA_MCP_CONFIG"]).read_text())["instances"]
        if not isinstance(records, dict) or not records:
            raise ValueError("at least one enrolled instance is required")
        return cls({key: _instance(value) for key, value in records.items()}, Path(os.environ["MULTICA_MCP_STATE_DIR"]))

    @staticmethod
    def _mailbox():
        return Mailbox.from_env()

    def _bind_tool(self, principal, request_id, name):
        # Both native write journals share this request-ID namespace.
        with closing(sqlite3.connect(self.ledger.path)) as db, db:
            db.execute("INSERT INTO gateway_request_tools VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                       (principal, request_id, name))
            row = db.execute("SELECT tool FROM gateway_request_tools WHERE principal=? AND request_id=?",
                             (principal, request_id)).fetchone()
            if row[0] != name:
                raise GatewayError("request_conflict")

    def _instance_for(self, principal, instance_id):
        instance = self.instances.get(instance_id)
        if instance is None or principal not in instance.principals:
            raise GatewayError("scope_unavailable")
        return instance

    def _scope(self, principal, instance_id, workspace_id):
        instance = self._instance_for(principal, instance_id)
        workspace = instance.workspaces.get(workspace_id)
        if workspace is None:
            raise GatewayError("scope_unavailable")
        return instance, workspace

    def _operations(self, instance, instance_id, *, coordinator_ids=None):
        http = NativeHTTP(origin=instance.origin, token=instance.token, allow_private_http=instance.allow_private_http)
        return NativeOperations(http, instance_id=instance_id, expected_user_id=instance.expected_user_id,
                                state_path=self.state_dir / "actions.sqlite3", coordinator_ids=coordinator_ids)

    def verify_t5_visibility(self, principal, binding):
        route = binding.data
        instance_id, workspace_id = route["instance_id"], route["workspace_id"]
        instance, _ = self._scope(principal, instance_id, workspace_id)
        try:
            self._operations(instance, instance_id).verify_issue_access(
                workspace_id, route["project_id"], route["issue_id"]
            )
        except (NativeOperationError, MulticaAPIError):
            raise GatewayError("scope_unavailable") from None

    @staticmethod
    def _reader(instance, workspace_id, project_id):
        return MulticaAPI(origin=instance.origin, token=instance.token, expected_user_id=instance.expected_user_id,
                          workspace_id=workspace_id, project_id=project_id, allow_private_http=instance.allow_private_http)

    def _verify_link(self, command):
        if command.mailbox_job_id is not None:
            if not command.mailbox_payload_hash or not command.mailbox_recipient:
                raise GatewayError("original_job_binding_unverified")
            original = self._mailbox().verify_job(job_id=command.mailbox_job_id, payload_hash=command.mailbox_payload_hash,
                                                  instance_id=command.instance_id, coordinator_id=command.coordinator_id,
                                                  workspace_id=command.workspace_id, project_id=command.project_id,
                                                  recipient=command.mailbox_recipient)
            if command.new_issue is not None and original["latest_result_version"] > 0:
                raise GatewayError("mailbox_job_already_reported")

    @staticmethod
    def _dispatch_adapter(instance, workspace, instance_id):
        http = NativeHTTP(origin=instance.origin, token=instance.token, allow_private_http=instance.allow_private_http)
        return MulticaDispatch(http, instance_id=instance_id, expected_user_id=instance.expected_user_id,
                               correlation_property_id=workspace.correlation_property_id,
                               mailbox_property_id=workspace.mailbox_property_id,
                               legacy_mailbox_property_id=workspace.legacy_mailbox_property_id)

    def _deliver(self, principal, request_id, command):
        instance, workspace = self._scope(principal, command.instance_id, command.workspace_id)
        if "dispatch_issue" not in instance.enabled_writes:
            raise GatewayError("write_capability_disabled")
        if command.coordinator_id != workspace.coordinator_id:
            raise GatewayError("coordinator_changed")
        if command.mailbox_recipient and command.mailbox_recipient != workspace.mailbox_recipient:
            raise GatewayError("mailbox_route_changed")
        current = self.ledger.get(principal, request_id)
        self._reader(instance, command.workspace_id, command.project_id).get_project()
        if current is not None and current.state == "confirmed":
            return asdict(self.ledger.accept(principal, request_id, command))
        if current is None or (current.state == "accepted"
                               and not self.ledger.intake_binding(principal, request_id).get("hold_reason")):
            self._verify_link(command)
        native = self._dispatch_adapter(instance, workspace, command.instance_id)
        return asdict(self.ledger.deliver(principal, request_id, command, native))

    def _intake_view(self, principal, request_id, delivery, link, native):
        binding = self.ledger.intake_binding(principal, request_id)
        coordinator_id = binding.get("coordinator_id")
        candidate_issue_id = None
        run = {"state": "unconfirmed"}
        if coordinator_id is None:
            acceptance = {"state": "unconfirmed", "reason": "frozen_coordinator_unavailable"}
        elif delivery.issue is None:
            acceptance = {"state": "unconfirmed", "reason": binding.get("hold_reason") or "issue_unconfirmed"}
            pending = self.ledger.get_command(principal, request_id)
            candidate_issue_id = binding.get("candidate_issue_id") or (pending.original_issue_id if pending else None)
        else:
            command = DispatchCommand(delivery.instance_id, delivery.workspace_id, delivery.project_id, coordinator_id,
                                      original_issue_id=delivery.issue.issue_id, mailbox_project_id=link["project_id"],
                                      mailbox_job_id=link["job_id"], mailbox_payload_hash=link["payload_hash"],
                                      mailbox_recipient=link["recipient"])
            acceptance, run = native.inspect_intake(command, delivery.issue, delivery.correlation)
        view = {"request_id": request_id, "job_id": link["job_id"], "payload_hash": link["payload_hash"],
                "coordinator_id": coordinator_id, "dispatch_state": delivery.state,
                "issue": asdict(delivery.issue) if delivery.issue else None,
                "candidate_issue_id": candidate_issue_id,
                "acceptance": acceptance, "run": run}
        if acceptance["state"] == "unconfirmed":
            view["follow_up"] = {"principal": principal, "next_check": "read_original_issue_and_coordinator_receipt"}
        return view

    def call(self, principal: str, name: str, arguments: dict, *,
             t5_binding=None, allow_pilot_scope=False, standard_grant=None) -> dict:
        try:
            return self._call(principal, name, arguments,
                              t5_binding=t5_binding, allow_pilot_scope=allow_pilot_scope,
                              standard_grant=standard_grant)
        except (GatewayError, NativeOperationError) as exc:
            return {"error": {"code": exc.code}}
        except (RequestConflict, ActionConflict):
            return {"error": {"code": "request_conflict"}}
        except HistoricalIssueUnverified as exc:
            return {"error": {"check": "issue_lookup", "code": exc.code, "source": "multica"}}
        except UnverifiedIssue:
            return {"error": {"code": "issue_evidence_unverified"}}
        except (MulticaAPIError, MailboxError) as exc:
            return {"error": {**exc.diagnostic(), "source": "task-mailbox" if isinstance(exc, MailboxError) else "multica"}}

    def _call(self, principal: str, name: str, arguments: dict, *,
              t5_binding=None, allow_pilot_scope=False, standard_grant=None) -> dict:
        if not isinstance(principal, str) or not principal.strip():
            raise GatewayError("unauthenticated")
        if name not in _TOOLS:
            raise GatewayError("unknown_tool")
        if not _VALIDATORS[name].is_valid(arguments):
            raise GatewayError("invalid_arguments")
        if (t5_binding is not None or allow_pilot_scope or standard_grant is not None) and (
                name != "reply_issue_thread" or not isinstance(t5_binding, Binding)
                or t5_binding.data["mode"] not in ("managed", "returned")
                or (allow_pilot_scope and t5_binding.data["mode"] != "managed")
                or not t5_binding.matches(arguments)):
            raise GatewayError("invalid_t5_binding")
        if standard_grant is not None and (
                allow_pilot_scope or not isinstance(standard_grant, StandardGrant)
                or standard_grant.binding != t5_binding or not standard_grant.relay_enabled
                or not standard_grant.active()):
            raise GatewayError("invalid_t5_binding")
        if name == "list_instances":
            return {"instances": [{"instance_id": key, "workspace_ids": sorted(inst.workspaces)}
                                  for key, inst in self.instances.items() if principal in inst.principals]}
        args = dict(arguments)
        instance_id = args.pop("instance_id")
        if name == "list_docs_workspaces":
            instance = self._instance_for(principal, instance_id)
            return self._operations(instance, instance_id).docs_workspaces()
        workspace_id = str(UUID(args["workspace_id"]))
        args["workspace_id"] = workspace_id
        if name in DOC_NATIVE_TOOLS:
            instance = self._instance_for(principal, instance_id)
            if not _TOOLS[name]["readOnly"]:
                if name not in instance.enabled_writes:
                    raise GatewayError("write_capability_disabled")
                args["request_id"] = str(UUID(args["request_id"]))
                self._bind_tool(principal, args["request_id"], name)
            return self._operations(instance, instance_id).call(principal, name, args)
        instance, workspace = self._scope(principal, instance_id, workspace_id)
        project_id = str(UUID(args["project_id"])) if "project_id" in args else None
        # Thread reads use native project and Issue visibility. Only replies need a route grant.
        if name == "reply_issue_thread":
            standard_scope = standard_grant is not None and (
                not standard_grant.delegated or t5_binding.data["mode"] == "managed"
            )
            if (project_id not in workspace.audit_thread_projects
                    and not allow_pilot_scope and not standard_scope):
                raise GatewayError("scope_unavailable")
            args["request_id"] = str(UUID(args["request_id"]))
        if not _TOOLS[name]["readOnly"] and name not in instance.enabled_writes:
            raise GatewayError("write_capability_disabled")
        if name in guard_read.DESCRIPTIONS:
            if (instance_id != guard_read.CARD["instance_id"]
                    or instance.expected_user_id != guard_read.VIEWER or len(instance.principals) != 1
                    or args.get("scope", guard_read.SCOPE) != guard_read.SCOPE
                    or any(args.get(k, v) != v for k, v in guard_read.CARD.items())):
                raise GatewayError("scope_unavailable")
            self._reader(instance, workspace_id, project_id).get_issue(guard_read.CARD["issue_id"])
            try:
                return guard_read.project(guard_read.fetch(instance), name, args)
            except PermissionError:
                raise GatewayError("scope_unavailable") from None
            except (OSError, ValueError, TypeError, KeyError, IndexError, HTTPException):
                raise GatewayError("authorization_unavailable") from None
        if name in WAKEUP_READ_TOOLS | WAKEUP_WRITES:
            ops = self._operations(instance, instance_id, coordinator_ids={workspace_id: workspace.coordinator_id})
            if name in WAKEUP_READ_TOOLS:
                return read_wakeup(ops, name, args)
            args["request_id"] = str(UUID(args["request_id"]))
            self._bind_tool(principal, args["request_id"], name)
            return write_wakeup(ops, principal, name, args, workspace.periodic_wakeup_projects)
        if not _TOOLS[name]["readOnly"]:
            self._bind_tool(principal, args["request_id"], name)
        if name in {"get_project", "get_issue", "list_issue_runs", "get_run"}:
            reader = self._reader(instance, workspace_id, project_id)
            if name == "list_issue_runs":
                return {"runs": [asdict(row) for row in reader.list_issue_runs(args["issue_id"])]}
            if name == "get_project":
                return asdict(reader.get_project())
            if name == "get_run":
                return asdict(reader.get_run(args["issue_id"], args["run_id"]))
            if args.get("include_checklist"):
                issue, checklist = reader.get_issue_with_checklist(args["issue_id"])
                return {**asdict(issue), "checklist": checklist}
            return asdict(reader.get_issue(args["issue_id"]))
        if name == "dispatch_issue":
            job = args.get("mailbox", {})
            raw = args.get("new_issue")
            if job and not workspace.mailbox_recipient:
                raise GatewayError("missing_mailbox_recipient")
            if raw and job:
                route = json.dumps({"job_id": job["job_id"], "payload_hash": job["payload_hash"],
                                    "report_route": "task-mailbox:original-job"}, ensure_ascii=False)
                raw = dict(raw, description=raw.get("description", "") +
                           "\n\n原信箱委托（核读原件，在原 job 回报）\n" + route)
            command = DispatchCommand(instance_id, workspace_id, project_id, workspace.coordinator_id,
                                      NewIssue(**raw) if raw else None, args.get("original_issue_id"),
                                      project_id if job else None, job.get("job_id"), job.get("payload_hash"),
                                      workspace.mailbox_recipient if job else None)
            return self._deliver(principal, args["request_id"], command)
        if name in {"get_dispatch", "get_dispatch_result", "get_dispatch_acceptance"}:
            request = args["request_id"]
            receipt = self.ledger.get(principal, request)
            if receipt is None or (receipt.instance_id, receipt.workspace_id, receipt.project_id) != (
                instance_id, workspace_id, project_id
            ):
                raise GatewayError("dispatch_unavailable")
            self._reader(instance, workspace_id, project_id).get_project()
            if name == "get_dispatch":
                return asdict(receipt)
            link = self.ledger.mailbox_link(principal, request)
            if link is None:
                raise GatewayError("dispatch_has_no_mailbox")
            if name == "get_dispatch_acceptance":
                if args["job_id"] != link["job_id"]:
                    raise GatewayError("dispatch_unavailable")
                native = self._dispatch_adapter(instance, workspace, instance_id)
                return self._intake_view(principal, request, receipt, link, native)
            return self._mailbox().receipt(job_id=link["job_id"], version=args["version"])
        operations = self._operations(instance, instance_id, coordinator_ids={workspace_id: workspace.coordinator_id})
        if standard_grant is not None:
            try:
                return operations.call(principal, name, args, standard_grant=standard_grant)
            except (NativeOperationError, MulticaAPIError) as exc:
                if standard_grant.delegated and (
                        getattr(exc, "http_status", None) in (401, 403, 404)
                        or exc.code in ("identity_mismatch", "scope_mismatch")):
                    raise GatewayError("scope_unavailable") from None
                raise
        if t5_binding is not None:
            return operations.call(principal, name, args, require_reply_lead=True)
        starts_run = (name in {"request_review", "rerun_run"}
                      or (name == "reply_issue_thread" and args["target_type"] == "agent")
                      or (name == "update_issue" and args.get("start_run")))
        if starts_run and instance_id == "tencent" and os.getenv("MULTICA_WAKE_GATE"):
            return dispatch_with_gate(operations, principal, name, args)
        return operations.call(principal, name, args)

    def recover(self, authorized_writers):
        """Resume frozen commands only for currently authorized principals; uncertain sends only reconcile."""
        totals = {"checked": 0, "confirmed": 0, "pending": 0, "errors": 0}
        enrolled = set().union(*(instance.principals for instance in self.instances.values()))
        for principal in sorted(enrolled.intersection(authorized_writers)):
            # Visit unknown before accepted so an inconclusive new send is not immediately retried.
            for state in ("unknown", "accepted"):
                cursor = ""
                while page := self.ledger.list_pending(principal, state=state, after_request_id=cursor):
                    for request_id in page:
                        command = self.ledger.get_command(principal, request_id)
                        if command is None:
                            continue
                        totals["checked"] += 1
                        try:
                            receipt = self._deliver(principal, request_id, command)
                        except (GatewayError, MulticaAPIError, UnverifiedIssue, RequestConflict, MailboxError):
                            totals["errors"] += 1
                        else:
                            totals["confirmed" if receipt["state"] == "confirmed" else "pending"] += 1
                    cursor = page[-1]
        return totals
