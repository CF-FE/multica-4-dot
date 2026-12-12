"""Enforce the host's selected T5 writer before the native action journal."""

from dataclasses import dataclass, fields
import json
import os
from pathlib import Path
import re
from uuid import UUID


_ROUTE = ("instance_id", "workspace_id", "project_id", "issue_id", "thread_id",
          "parent_id", "target_type", "target_id", "request_id")
_IDS = {"workspace_id", "project_id", "issue_id", "thread_id", "parent_id", "target_id", "request_id"}


def _normalized_uuid(value):
    if not isinstance(value, str):
        return None
    try:
        return str(UUID(value))
    except ValueError:
        return None


@dataclass(frozen=True)
class T5ReplyFence:
    principal: str
    oauth_client_id: str
    instance_id: str
    workspace_id: str
    project_id: str
    issue_id: str
    thread_id: str
    parent_id: str
    target_type: str
    target_id: str
    request_id: str

    @classmethod
    def from_env(cls):
        name = "MULTICA_MCP_T5_REPLY_FENCE"
        value = os.getenv(name)
        if value is None:
            return None
        path = Path(value)
        if not path.is_absolute() or path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o022:
            raise ValueError(f"{name} must name an absolute protected policy file")
        try:
            raw = json.loads(path.read_bytes())
        except (OSError, ValueError):
            raise ValueError(f"{name} cannot be read as JSON") from None
        return cls.parse(raw)

    @classmethod
    def parse(cls, raw):
        if (not isinstance(raw, dict) or raw.keys() != {field.name for field in fields(cls)}
                or any(not isinstance(value, str) or not value for value in raw.values())
                or not all(_normalized_uuid(raw[key]) == raw[key] for key in _IDS)
                or not re.fullmatch(r"github:[1-9][0-9]{0,29}", raw["principal"])
                or not re.fullmatch(r"[A-Za-z0-9._:-]{1,256}", raw["oauth_client_id"])
                or not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", raw["instance_id"])
                or raw["target_type"] != "agent"):
            raise ValueError("invalid T5 reply fence")
        return cls(**raw)

    def is_client(self, caller):
        return caller.oauth_client_id == self.oauth_client_id

    def is_writer(self, caller):
        return self.is_client(caller) and caller.principal == self.principal and "write" in caller.scopes

    @property
    def route(self):
        return self.issue_id, self.parent_id

    def allows(self, caller, action, arguments, *, write):
        if not write:
            return True
        if action == "create_issue_wakeup" and reply_route(arguments) == self.route:
            return False
        protected = action == "reply_issue_thread" and reply_route(arguments) == self.route
        if not protected:
            return not self.is_client(caller)
        if not self.is_writer(caller):
            return False
        return all(((_normalized_uuid(arguments.get(key)) if key in _IDS else arguments.get(key))
                    == getattr(self, key)) for key in _ROUTE)


def reply_route(arguments):
    return tuple(_normalized_uuid(arguments.get(key)) for key in ("issue_id", "parent_id"))
