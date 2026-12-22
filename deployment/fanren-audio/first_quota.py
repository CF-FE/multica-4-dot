"""One immutable spend per managed attempt, shared by all releases of an episode.

The caller checks the live ticket, grant, prior Job and independent defect
evidence. Debit in the guarded claim callback, before writing/launching a Job.
A failed or interrupted debit-to-Job handoff is never refunded automatically.
"""
from contextlib import closing
import json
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


def _sidecars(path, missing):
    for suffix in ("-journal", "-shm", "-wal"):
        sidecar = path.with_name(path.name + suffix)
        try:
            _check_path(sidecar)
        except FileNotFoundError:
            continue
        if missing:
            raise ValueError("orphaned quota transaction")


def _validate_segment(binding):
    # The release compiler checks the actual source bytes and plan. Retain only
    # immutable coordinates here so that a different release cannot mix halves.
    segment = binding["segment"]
    if not isinstance(segment, dict) or set(segment) != {
            "parent","slot","sibling","projection","plan_sha256","byte_range","units"}:
        raise ValueError("incomplete segment binding")
    parent, slot, other = (segment[k] for k in ("parent","slot","sibling"))
    for item in (parent, slot, other):
        if (not isinstance(item, dict) or set(item) != {"turn","id","speaker","start","end","sha256"}
                or type(item["start"]) is not int or type(item["end"]) is not int
                or not 0 <= item["start"] < item["end"]
                or not isinstance(item["turn"],str) or not re.fullmatch("[0-9]{3}",item["turn"])
                or not isinstance(item["speaker"],str) or not item["speaker"]
                or item["turn"] != parent["turn"] or item["speaker"] != parent["speaker"]
                or item["id"] != f'T{item["turn"]}_{item["start"]:03}_{item["end"]:03}'):
            raise ValueError("invalid segment coordinates")
    for value in (parent["sha256"], slot["sha256"], other["sha256"],
                  segment["projection"], segment["plan_sha256"]):
        if not isinstance(value,str) or not re.fullmatch("[a-f0-9]{64}",value):
            raise ValueError("invalid segment pin")
    left, right = sorted((slot,other), key=lambda x:x["start"])
    bounds = segment["byte_range"]
    if (type(segment["units"]) is not int or not 0 < segment["units"] <= slot["end"]-slot["start"]
            or binding.get("units") != segment["units"]
            or parent["start"] != 0 or left["start"] != 0 or left["end"] != right["start"]
            or right["end"] != parent["end"] or slot["id"] != binding["slot_id"]
            or slot["sha256"] != binding["text_sha256"] or not isinstance(bounds,list)
            or len(bounds) != 2 or any(type(v) is not int for v in bounds)
            or not slot["start"] <= bounds[0] <= 4*slot["start"]
            or not slot["end"]-slot["start"] <= bounds[1]-bounds[0] <= 4*(slot["end"]-slot["start"])):
        raise ValueError("invalid split coverage")
    return segment


def _check_split(previous, binding, segment, action, limits):
    current = segment["slot"]
    same = []
    for row in previous:
        saved = row[12]
        if (not saved or row[6] != binding["freeze_sha256"]
                or row[5] != saved["slot"]["id"] or row[7] != saved["slot"]["sha256"]
                or saved["projection"] != segment["projection"] or saved["parent"] != segment["parent"]):
            raise ValueError("whole turn or changed projection")
        if row[5] == current["id"]:
            if saved != segment:
                raise ValueError("changed segment plan")
            same.append(row)
        else:
            left, right = sorted((saved,segment), key=lambda s:s["slot"]["start"])
            if (saved["slot"] != segment["sibling"] or saved["sibling"] != current
                    or left["byte_range"][1] != right["byte_range"][0]):
                raise ValueError("inconsistent sibling")
    if current["start"] and not any(r[5] == segment["sibling"]["id"] and r[10] == PRODUCE for r in previous):
        raise ValueError("missing first segment")
    if action == PRODUCE:
        if same:
            raise ValueError("first recording already charged")
    elif (sum(r[10] == PRODUCE for r in same) != 1
          or sum(r[10] == REWORK for r in previous) >= limits["per_slot"]):
        raise ValueError("missing matching first recording or parent retry limit")


def _charge(folder, binding, action, wall_seconds, limits, write, *, existing=False):
    validate_limits(limits, wall_seconds)
    if action not in (PRODUCE, REWORK):
        raise ValueError("unsupported recording action")
    for key in ("workspace_id", "project_id", "issue_id", "registration_id", "grant_id"):
        value = binding[key]
        if not isinstance(value, str) or not UUID(value).int or str(UUID(value)) != value:
            raise ValueError("invalid recording identity")
    slot = binding["slot_id"]
    segment = _validate_segment(binding) if "segment" in binding else None
    target = segment["parent"]["id"] if segment else slot
    match = re.fullmatch(r"T([0-9]{3,})_000_([0-9]{3,})", target)
    if (not match or not all(map(int, match.groups()))
            or not re.fullmatch(r"[0-9]{2}-[0-9]{2}", binding["episode"])
            or not all(re.fullmatch("[0-9a-f]{64}", binding[k]) for k in ("freeze_sha256", "text_sha256"))):
        raise ValueError("invalid frozen whole turn")
    turn = int(match[1])
    path = folder / "first-quota.sqlite3"
    try:
        _check_path(path)
    except FileNotFoundError:
        if existing:
            raise ValueError("required transferred quota ledger unavailable")
        if not folder.is_dir() or folder.resolve() != folder or path.is_symlink():
            raise ValueError("invalid quota directory")
        ledger = folder / "role-first-v1"
        if ledger.is_dir() and any(ledger.rglob("attempt.json")):
            raise ValueError("reconcile prior claims before initializing a quota ledger")
        missing = True
    else:
        missing = False

    _sidecars(path, missing)

    # A preview never creates an on-disk ledger or reserves a slot.
    mode = ("rw" if existing else "rwc") if write else "ro"
    dbname = ":memory:" if missing and not write else path.as_uri() + "?mode="+mode
    with closing(sqlite3.connect(dbname, uri=True)) as db, db:
        if write:
            _check_path(path)
        if missing:
            _schema(db)
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        rows, owner, current = _history(db, binding, turn)
        previous = [row for row in rows if row[4] == turn]
        if segment:
            _check_split(previous, binding, segment, action, limits)
        elif any(r[12] is not None for r in previous):
            raise ValueError("split already charged")
        elif action == PRODUCE:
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
    extra = "segment" if any(c[1]=="segment" for c in db.execute("PRAGMA table_info(debits)")) else "NULL"
    rows = db.execute(f"""SELECT workspace, project, issue, episode, turn, slot, freeze, body,
                         registration, grant_id, action, seconds, {extra} FROM debits""").fetchall()
    rows = [r[:12] + (json.loads(r[12]) if r[12] is not None else None,) for r in rows]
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
        columns = "workspace, project, issue, episode, turn, slot, freeze, body, registration, grant_id, action, seconds"
        values = (*owner, *current, registration, binding["grant_id"], action, wall_seconds)
        if "segment" in binding:
            if not any(c[1]=="segment" for c in db.execute("PRAGMA table_info(debits)")):
                db.execute("ALTER TABLE debits ADD COLUMN segment TEXT")
            columns += ", segment"
            values += (json.dumps(binding["segment"],sort_keys=True),)
        placeholders = ",".join("?" for _ in values)
        db.execute(f"INSERT INTO debits ({columns}) VALUES ({placeholders})", values)
    return counts


def preview(folder, binding, action, wall_seconds, limits, *, existing=False):
    return _charge(folder, binding, action, wall_seconds, limits, False,existing=existing)


def reserve(folder, binding, action, wall_seconds, limits, *, existing=False):
    return _charge(folder, binding, action, wall_seconds, limits, True,existing=existing)


def confirm(folder, binding, action, wall_seconds=180):
    """Verify a charge without initializing or migrating the ledger."""
    segment = _validate_segment(binding) if "segment" in binding else None
    match = re.fullmatch(r"T([0-9]{3,})_000_([0-9]{3,})", binding["slot_id"])
    if not segment and (not match or not all(map(int, match.groups()))):
        raise ValueError("unverified whole slot")
    path = folder/"first-quota.sqlite3"
    _check_path(path)
    _sidecars(path, False)
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("BEGIN")
        extra = "segment" if any(c[1]=="segment" for c in db.execute("PRAGMA table_info(debits)")) else "NULL"
        row = db.execute(f"""SELECT workspace, project, issue, episode, turn, slot, freeze, body,
                            grant_id, action, seconds, {extra} FROM debits WHERE registration=?""",
                         (binding["registration_id"],)).fetchone()
        if not row or action not in (PRODUCE,REWORK) or row[:-1] != (
                binding["workspace_id"],binding["project_id"],binding["issue_id"],binding["episode"],
                int(segment["slot"]["turn"] if segment else match[1]),binding["slot_id"],binding["freeze_sha256"],
                binding["text_sha256"],binding["grant_id"],action,wall_seconds
        ) or (row[-1] is not None if segment is None else not row[-1] or json.loads(row[-1]) != segment):
            raise ValueError("unverified segment debit")
