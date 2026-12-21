"""One immutable spend per managed attempt, shared by all releases of an episode.

The caller checks the live ticket, grant, prior Job and independent defect
evidence. Debit in the guarded claim callback, before writing/launching a Job.
A failed or interrupted debit-to-Job handoff is never refunded automatically.
"""
from contextlib import closing
import re
import sqlite3
import stat
from uuid import UUID

LIMITS = dict(first=100, rework=20, per_slot=2, claims=120, calls=120, gpu_seconds=14400)
PRODUCE = "recording.produce"
REWORK = "recording.rework"


def validate_limits(limits, wall_seconds=180):
    if (not isinstance(limits, dict) or limits.keys() != LIMITS.keys()
            or any(type(limits[k]) is not int or not 0 <= limits[k] <= cap for k, cap in LIMITS.items())
            or type(wall_seconds) is not int or not 0 < wall_seconds <= limits["gpu_seconds"]):
        raise ValueError("invalid recording limits")


def _check_path(path):
    if path.resolve() != path:
        raise ValueError("redirected quota path")
    for node in (*path.parents, path):
        info = node.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("linked quota path")
    if not stat.S_ISREG(path.stat().st_mode) or path.stat().st_nlink != 1:
        raise ValueError("invalid quota ledger")


def _charge(folder, binding, action, wall_seconds, limits, write):
    validate_limits(limits, wall_seconds)
    if action not in (PRODUCE, REWORK):
        raise ValueError("unsupported recording action")
    for key in ("workspace_id", "project_id", "issue_id", "registration_id", "grant_id"):
        value = binding[key]
        if not isinstance(value, str) or not UUID(value).int or str(UUID(value)) != value:
            raise ValueError("invalid recording identity")
    slot = binding["slot_id"]
    match = re.fullmatch(r"T([0-9]{3,})_000_([0-9]{3,})", slot)
    if (not match or not all(map(int, match.groups()))
            or not re.fullmatch(r"[0-9]{2}-[0-9]{2}", binding["episode"])
            or not all(re.fullmatch("[0-9a-f]{64}", binding[k]) for k in ("freeze_sha256", "text_sha256"))):
        raise ValueError("invalid frozen whole turn")
    turn = int(match[1])
    path = folder / "first-quota.sqlite3"
    try:
        _check_path(path)
    except FileNotFoundError:
        if not folder.is_dir() or folder.resolve() != folder or path.is_symlink():
            raise ValueError("invalid quota directory")
        ledger = folder / "role-first-v1"
        if ledger.is_dir() and any(ledger.rglob("attempt.json")):
            raise ValueError("reconcile prior claims before initializing a quota ledger")
        missing = True
    else:
        missing = False

    for suffix in ("-journal", "-shm", "-wal"):
        sidecar = path.with_name(path.name + suffix)
        try:
            _check_path(sidecar)
        except FileNotFoundError:
            continue
        if missing:
            raise ValueError("orphaned quota transaction")

    # A preview never creates an on-disk ledger or reserves a slot.
    dbname = ":memory:" if missing and not write else path.as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(dbname, uri=True)) as db, db:
        if write:
            _check_path(path)
        if missing:
            _schema(db)
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        rows, owner, current = _history(db, binding, turn)
        previous = [row for row in rows if row[4] == turn]
        if action == PRODUCE:
            if previous:
                raise ValueError("first recording already charged")
        elif (sum(row[10] == PRODUCE for row in previous) != 1
              or any(row[4:8] != current for row in previous)
              or len(previous) > limits["per_slot"]):
            raise ValueError("missing matching first recording or retry limit")
        return _post(db, rows, owner, current, binding, action, wall_seconds, limits, write)


def _schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS debits (
        workspace TEXT, project TEXT, issue TEXT, episode TEXT, turn INTEGER, slot TEXT,
        freeze TEXT, body TEXT, registration TEXT PRIMARY KEY, grant_id TEXT,
        action TEXT, seconds INTEGER, charged_at TEXT DEFAULT CURRENT_TIMESTAMP)""")


def _history(db, binding, turn):
    slot = binding["slot_id"]
    rows = db.execute("""SELECT workspace, project, issue, episode, turn, slot, freeze, body,
                         registration, grant_id, action, seconds FROM debits""").fetchall()
    owner = tuple(binding[k] for k in ("workspace_id", "project_id", "issue_id", "episode"))
    current = (turn, slot, binding["freeze_sha256"], binding["text_sha256"])
    registration = binding["registration_id"]
    if any(row[:4] != owner or row[8] == registration or row[10] not in (PRODUCE, REWORK)
           or type(row[11]) is not int or row[11] <= 0 for row in rows):
        raise ValueError("foreign ledger or attempt already charged")
    return rows, owner, current


def _post(db, rows, owner, current, binding, action, wall_seconds, limits, write):
    """Shared episode totals and insertion, after the caller checks the turn in this transaction."""
    registration = binding["registration_id"]
    first = sum(row[10] == PRODUCE for row in rows) + (action == PRODUCE)
    total = len(rows) + 1
    counts = dict(first=first, rework=total-first, claims=total, calls=total,
                  gpu_seconds=sum(row[11] for row in rows) + wall_seconds)
    if any(count > limits[key] for key, count in counts.items()):
        raise ValueError("episode recording quota exhausted")
    if write:
        db.execute("""INSERT INTO debits (workspace, project, issue, episode, turn, slot,
                      freeze, body, registration, grant_id, action, seconds)
                      VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (*owner, *current, registration, binding["grant_id"], action, wall_seconds))
    return counts


def preview(folder, binding, action, wall_seconds, limits):
    return _charge(folder, binding, action, wall_seconds, limits, False)


def reserve(folder, binding, action, wall_seconds, limits):
    return _charge(folder, binding, action, wall_seconds, limits, True)
