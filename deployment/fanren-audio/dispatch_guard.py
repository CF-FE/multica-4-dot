"""A short-lived proof that the current Mac dispatch passed the continuation gate."""

from contextlib import contextmanager
from hashlib import sha256
import fcntl
import json
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from uuid import UUID

SITE_KEYS = ("workspace_id", "project_id", "issue_id", "registration_id", "target_revision", "slot_id")
POLICY = Path("/Users/ghy/work/github-ghy/fanren-work/workflows/pace/project-policy.json")
REFUSED = "audio repair admission missing or stale; use the original audio-cycle resume"


def read_private(path, limit=4096):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_size > limit):
            raise ValueError(REFUSED)
        value = stream.read(limit + 1)
        if len(value) > limit:
            raise ValueError(REFUSED)
        return value


def active(root):
    value = read_private(root / "production/active", 65).decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError(REFUSED)
    if Path(__file__).resolve() != root / "production" / value / "fanren-audio/dispatch_guard.py":
        raise ValueError(REFUSED)
    return value


def lock_directory(root):
    directory = root / "cycle/locks"
    info = directory.stat()
    if (directory.resolve() != directory or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o077):
        raise ValueError(REFUSED)
    return directory


def binding(coords, run, comment):
    try:
        site = {name: coords[name] for name in SITE_KEYS}
        for value in (*(site[name] for name in SITE_KEYS[:4]), run, comment):
            if not isinstance(value, str) or str(UUID(value)) != value or UUID(value).int == 0:
                raise ValueError(REFUSED)
        if type(site["target_revision"]) is not int or site["target_revision"] < 1:
            raise ValueError(REFUSED)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", site["slot_id"]):
            raise ValueError(REFUSED)
    except (TypeError, KeyError, ValueError) as error:
        raise ValueError(REFUSED) from error
    return dict(site, run_id=run, comment_id=comment)


def serialize(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def prefix(scope):
    return ".dispatch-guard-" + sha256(serialize(scope)).hexdigest() + "-"


@contextmanager
def authorized(root, coords, run, comment, policy_sha256):
    """Hold this proof only around the original bridge submission."""
    root = Path(root)
    scope = binding(coords, run, comment)
    current = active(root)
    directory = lock_directory(root)
    if policy_sha256 != sha256(POLICY.read_bytes()).hexdigest():
        raise ValueError(REFUSED)
    with TemporaryDirectory(dir=directory, prefix=prefix(scope)) as scratch:
        path = Path(scratch)
        descriptor = os.open(path / "live.lock", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "wb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            value = dict(scope=scope, release=current, policy_sha256=policy_sha256)
            with (path / "write").open("xb") as stream:
                stream.write(serialize(value))
            os.chmod(path / "write", 0o600)
            os.replace(path / "write", path / "proof.json")
            yield


def held_scope(scope):
    # Standalone callback loaded via runpy. Enforce the freeze even for a stale caller.
    bindings = Path(__file__).with_name("role_scopes.json")
    data = json.loads(read_private(bindings, 256_000))
    episode = data["episodes"].get(scope["issue_id"])
    if not episode:
        return False
    slot = scope["slot_id"]
    return any(slot in g["targets"] or slot == g["representative"] for g in episode["groups"].values())


def verify(root, expected):
    """Called after the ordinary ticket and native authorization checks."""
    root = Path(root)
    try:
        scope = binding(expected, expected["run_id"], expected["comment_id"])
        if held_scope(scope):
            raise ValueError(REFUSED)
        wanted = dict(scope=scope, release=active(root), policy_sha256=sha256(POLICY.read_bytes()).hexdigest())
        matches = 0
        for candidate in lock_directory(root).glob(prefix(scope) + "*"):
            if candidate.resolve() != candidate or not candidate.is_dir():
                continue
            try:
                # A unique lock per holder prevents a later Run from reviving stale proof.
                lock_fd = os.open(candidate / "live.lock", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(lock_fd, "rb") as lock:
                    info = os.fstat(lock.fileno())
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                        continue
                    if read_private(candidate / "proof.json") != serialize(wanted):
                        continue
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        matches += 1
            except FileNotFoundError:
                # The dispatch may finish while we scan its short-lived directory.
                continue
        if (matches != 1 or active(root) != wanted["release"]
                or sha256(POLICY.read_bytes()).hexdigest() != wanted["policy_sha256"]):
            raise ValueError(REFUSED)
    except (OSError, KeyError, UnicodeError, ValueError) as error:
        raise ValueError(REFUSED) from error
