"""Share a durable issue reservation between the two managed wakeup writers."""

from contextlib import closing
from pathlib import Path
import os
import re
import sqlite3
from time import time_ns


_UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_TOKEN = re.compile(r"[0-9a-f]{64}")
_ACTIONS = frozenset({"claim", "complete", "abort", "status"})
_OWNERS = frozenset({"cloud", "tencent"})
_COOLDOWN_MS = 180_000
_ROW = """SELECT workspace_id, project_id, owner, completed_at_ms
    FROM unblock_wakeup_reservations WHERE issue_id = ? AND token = ?"""
_TABLE_EXISTS = """SELECT 1 FROM sqlite_master
    WHERE type = 'table' AND name = 'unblock_wakeup_reservations'"""


def _binding(db, issue_id, token, scope):
    row = db.execute(_ROW, (issue_id, token)).fetchone()
    if row is None:
        return "absent"
    if row[:3] != scope:
        return "mismatch"
    return "pending" if row[3] is None else "done"


def gate(db_path, action, workspace_id, project_id, issue_id, token, owner) -> str:
    """Return won, pending, done, busy, released, or absent.

    The existing database is the authority. Only a fresh won result permits
    an attempt. Complete after confirming the native write. Abort is reserved
    for the claim winner with positive evidence no native write was attempted.
    A pending reservation survives process loss and has no expiry.
    Confirmed cloud writes can be followed immediately by another verified
    cloud operation. All other owner pairs have a three-minute cooldown.
    """
    if not isinstance(action, str) or action not in _ACTIONS:
        raise ValueError("invalid wakeup gate action")
    if not isinstance(owner, str) or owner not in _OWNERS:
        raise ValueError("invalid wakeup gate owner")
    if not all(isinstance(value, str) and _UUID.fullmatch(value) for value in (
        workspace_id, project_id, issue_id
    )):
        raise ValueError("invalid wakeup gate scope")
    if not isinstance(token, str) or not _TOKEN.fullmatch(token):
        raise ValueError("invalid wakeup gate token")

    path = os.fspath(db_path)
    if not isinstance(path, str) or path in ("", ":memory:") or "\x00" in path:
        raise ValueError("wakeup gate requires the existing durable ledger")
    uri = Path(path).resolve(strict=True).as_uri()
    scope = (workspace_id, project_id, owner)
    if action == "status":
        with closing(sqlite3.connect(uri + "?mode=ro", uri=True, timeout=10)) as db:
            if db.execute(_TABLE_EXISTS).fetchone() is None:
                return "absent"
            state = _binding(db, issue_id, token, scope)
            return "absent" if state == "mismatch" else state

    with closing(sqlite3.connect(uri + "?mode=rw", uri=True, timeout=10)) as db:
        db.execute("PRAGMA synchronous = FULL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            if action == "claim":
                return _claim(db, issue_id, token, scope)
            if db.execute(_TABLE_EXISTS).fetchone() is None:
                return "absent"
            result = _binding(db, issue_id, token, scope)
            if result != "pending":
                return "absent" if result == "mismatch" else result
            if action == "complete":
                db.execute("""
                    UPDATE unblock_wakeup_reservations
                    SET completed_at_ms = max(claimed_at_ms, ?)
                    WHERE issue_id = ? AND token = ?
                """, (time_ns() // 1_000_000, issue_id, token))
                return "done"
            db.execute("""
                DELETE FROM unblock_wakeup_reservations
                WHERE issue_id = ? AND token = ?
            """, (issue_id, token))
            return "released"


def _claim(db, issue_id, token, scope):
    # The issue ID is independent of the current project. A project move
    # cannot grant another writer the right to send over an unresolved POST.
    db.execute("""
        CREATE TABLE IF NOT EXISTS unblock_wakeup_reservations (
            issue_id TEXT NOT NULL,
            token TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            project_id TEXT NOT NULL,
            owner TEXT NOT NULL CHECK (owner IN ('cloud', 'tencent')),
            claimed_at_ms INTEGER NOT NULL,
            completed_at_ms INTEGER CHECK (completed_at_ms >= claimed_at_ms),
            PRIMARY KEY (issue_id, token)
        ) WITHOUT ROWID
    """)
    db.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS unblock_wakeup_pending_issue
        ON unblock_wakeup_reservations(issue_id) WHERE completed_at_ms IS NULL
    """)
    state = _binding(db, issue_id, token, scope)
    if state == "mismatch":
        return "busy"
    if state != "absent":
        return state
    now_ms = time_ns() // 1_000_000
    held = db.execute("""
        SELECT 1 FROM unblock_wakeup_reservations WHERE issue_id = ?
        AND (completed_at_ms IS NULL OR
             (completed_at_ms > ? AND (owner <> 'cloud' OR ? <> 'cloud')))
        LIMIT 1
    """, (issue_id, now_ms - _COOLDOWN_MS, scope[2])).fetchone()
    if held is not None:
        return "busy"
    db.execute("""
        INSERT INTO unblock_wakeup_reservations
        (issue_id, token, workspace_id, project_id, owner, claimed_at_ms)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (issue_id, token, *scope, now_ms))
    return "won"
