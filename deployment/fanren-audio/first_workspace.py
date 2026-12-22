"""Read-only admission for an existing, independently handed-off Win recording ledger.

The publisher pins the operator's receipt outside both the episode and the candidate.
A protected writer and Guard reconciliation remain necessary for post-pin appends.
This module never creates a directory, ledger, grant, service or transfer.
"""
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import re
import sqlite3
import stat
import subprocess

from first_episode import canonical, digest, load, require, uuid
from first_quota import PRODUCE, REWORK, validate_limits

ROOT = Path("C:/ProgramData/Multica179Ledger")
# Intentionally empty until a separate release review pins a real maintenance receipt.
TRUSTED = {}
COLUMNS = ("rowid,workspace,project,issue,episode,turn,slot,freeze,body,registration,"
           "grant_id,action,seconds,charged_at")


def _secure(paths):
    """Require elevated administrators and SYSTEM, not the shared login SID."""
    require(os.name=="nt" and platform.node().upper()=="DESKTOP-URC4GN2", "unverified recording host")
    shell=Path("C:/Windows/System32/WindowsPowerShell/v1.0")
    script=r"""
$ErrorActionPreference="Stop"
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
if ($id.Name -ine "$([Environment]::MachineName)\admin") { throw "unexpected operator" }
if ([IO.DriveInfo]::new('C').DriveType -ne 'Fixed') { throw "wrong volume" }
if (!([Security.Principal.WindowsPrincipal]$id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw "elevation required" }
$allowed=@("S-1-5-32-544","S-1-5-18")
foreach ($p in ($env:RECORD_PATHS | ConvertFrom-Json)) {
  $acl=Get-Acl -LiteralPath $p
  $sid=[Security.Principal.SecurityIdentifier]
  if ($acl.GetOwner($sid).Value -notin $allowed) { throw "unknown owner" }
  $list=@($acl.GetAccessRules($true,$true,$sid))
  if (!$list.Count) { throw "no controlled ACL" }
  foreach ($ace in $list) {
    if ($ace.AccessControlType -eq 'Allow' -and $ace.IdentityReference.Value -notin $allowed) {
      throw "shared workspace"
    }
  }
}
Write-Output 'matched'
"""
    out=subprocess.check_output([str(shell/"powershell.exe"),"-NonInteractive","-NoProfile","-Command",script],
            env=dict(os.environ,RECORD_PATHS=canonical([str(p) for p in paths]).decode(),PSModulePath=str(shell/"Modules")),
            stdin=subprocess.DEVNULL,timeout=15)
    require(out.strip()==b"matched","ACL not verified")


def _stat(path, directory=False):
    for node in (path,*path.parents):
        info=node.lstat()
        require(not stat.S_ISLNK(info.st_mode) and
                not getattr(info,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT,"linked workspace")
    require(path.is_absolute() and path.resolve(strict=True)==path,"redirected workspace")
    info=path.stat()
    require(stat.S_ISDIR(info.st_mode) if directory else
            stat.S_ISREG(info.st_mode) and info.st_nlink==1,"unexpected workspace object")
    return info


def supervisor_snapshot(receipt_id):
    """Deployment hook, not supplied by the candidate or the local ledger.

    A trusted supervisor must read an independent, current Guard and Job view by
    handoff ID. Return the ordered suffix (original binding and exact debit hash
    per committed claim), verified original execution IDs and at most one current
    transition. Refuse stale, unknown, competing or unreturned operations.
    """
    from first_bridge import SCHEDULER
    require(SCHEDULER is not None,"no trusted reconciliation provider")
    return SCHEDULER.ledger(uuid(receipt_id))


def _continuity(path, spec, handoff, rows):
    import first_cast
    from managed_voice import WALL_SECONDS
    from first_quota import _validate_segment
    proof=supervisor_snapshot(handoff["receipt_id"])
    require(proof["receipt_id"]==handoff["receipt_id"] and proof["settled_others"] is True
            and proof["exclusive"] is True and proof["old_writer_disabled"] is True,
            "unresolved supervisor state")
    suffix=rows[handoff["prior_count"]:]
    require(len(suffix)==len(proof["debits"]), "missing or extra ledger suffix")
    seen=set()

    def verify_claim(item, *, committed=True):
        b=item["binding"]
        require(type(item["retry"]) is int and item["retry"] in (0,1,2), "invalid retry")
        action=REWORK if item["retry"] else PRODUCE
        slot=b["slot_id"]
        require(re.fullmatch(r"T[0-9]{3,}_[0-9]{3,}_[0-9]{3,}",slot)
                and b["registration_id"]==first_cast.registration_id(spec["issue_id"],spec["freeze"]["sha256"],slot,item["retry"])
                and all(b[k]==spec[k] for k in ("episode","workspace_id","project_id","issue_id","grant_id"))
                and b["freeze_sha256"]==spec["freeze"]["sha256"]
                and first_cast.slot_pin(b)==spec["dispatch_pins"][slot]
                and item["claim_committed"] is committed,"different original claim")
        if "segment" in b:
            _validate_segment(b)
        else:
            require(slot.split("_")[1]=="000" and int(slot.split("_")[2])>0,"invalid whole slot")
        # Match the exact original Guard execution without exposing subjects.
        from uuid import uuid5,NAMESPACE_URL
        obj=object.__new__(first_cast.EpisodeCast)
        obj.binding,obj.slot=b,slot
        subject=obj.claim_subject()
        identity=digest(canonical([spec["project_id"],"recording.claim",subject]))
        require(item["execution"]==str(uuid5(NAMESPACE_URL,"guard.operation/v1/"+identity)),
                "foreign claim execution")
        return b,action,subject

    for row,item in zip(suffix,proof["debits"]):
        b,action,_=verify_claim(item)
        require(row[5]==int(b["slot_id"].split("_")[0][1:]) and row[6]==b["slot_id"]
                and row[8]==b["text_sha256"] and row[9]==b["registration_id"] and row[10]==b["grant_id"]
                and row[11]==action and row[12]==WALL_SECONDS and digest(canonical(row))==item["row_sha256"]
                and (load(row[14].encode()) if row[14] is not None else None)==b.get("segment")
                and item["execution"] not in seen,"unverified debit")
        seen.add(item["execution"])
    pending=path.parent/"first-claim.pending.json"
    current=proof["current"]
    if current is None:
        require(not pending.exists() and not pending.is_symlink(),"pending claim unresolved")
        return
    b,_,subject=verify_claim(current, committed=current["phase"]!="preparing")
    coords=current["coordinates"]
    require(uuid(coords["run_id"])==os.environ.get("MULTICA_TASK_ID")
            and uuid(coords["window_id"]) and uuid(coords["dispatch_id"])
            and spec["writer"]==os.environ.get("MULTICA_AGENT_ID"),"other active run")
    _stat(pending)
    require(canonical(load(pending.read_bytes()))==canonical(dict(binding=b,execution=coords,subject=subject)),
            "different pending claim")
    if current["phase"] in ("preparing","claim_committed"):
        require(current["execution"] not in seen and all(r[9]!=b["registration_id"] for r in rows),
                "claim already debited")
    else:
        require(current["phase"]=="debited" and suffix and current["execution"]==proof["debits"][-1]["execution"],
                "unresolved active debit")


def _ledger(path, spec, handoff, history):
    info=_stat(path)
    require(info.st_ino and [info.st_dev,info.st_ino]==handoff["ledger_id"],"different ledger object")
    for suffix in ("-journal","-shm","-wal"):
        side=path.with_name(path.name+suffix)
        require(not side.exists() and not side.is_symlink(),"busy or unreconciled quota ledger")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        require(db.execute("PRAGMA journal_mode").fetchone()==("delete",),"unverified journal mode")
        db.execute("BEGIN")
        require(db.execute("PRAGMA quick_check").fetchall()==[("ok",)],"damaged ledger")
        columns=[r[1] for r in db.execute("PRAGMA table_xinfo(debits)")]
        expected=COLUMNS.split(",")[1:]
        require(columns in (expected,expected+["segment"]) and
                db.execute("SELECT type FROM sqlite_master WHERE name='debits'").fetchone()==("table",)
                and not db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name='debits'").fetchone(),
                "changed debit schema")
        extra="segment" if "segment" in columns else "NULL"
        rows=db.execute(f"SELECT {COLUMNS},{extra} FROM debits ORDER BY rowid").fetchall()
    require(os.path.samestat(info,_stat(path)),"ledger replaced")
    n=handoff["prior_count"]
    require(type(n) is int and 0<=n<=len(rows) and digest(canonical(rows[:n]))==handoff["prior_sha256"],
            "prior debits missing or changed")
    owner=(spec["workspace_id"],spec["project_id"],spec["issue_id"],spec["episode"])
    for index,row in enumerate(rows,1):
        require(row[0]==index and row[1:5]==owner and row[7]==spec["freeze"]["sha256"]
                and row[11] in (PRODUCE,REWORK) and type(row[12]) is int and row[12]>0,
                "inconsistent debit history")
        uuid(row[9])
        uuid(row[10])
    require(len(set(r[9] for r in rows))==len(rows),"duplicate charge")
    if not history:
        _continuity(path,spec,handoff,rows)
        caps=spec["limits"]
        validate_limits(caps)
        require(len(rows)<=min(caps["claims"],caps["calls"]) and sum(r[12] for r in rows)<=caps["gpu_seconds"]
                and sum(r[11]==PRODUCE for r in rows)<=caps["first"]
                and sum(r[11]==REWORK for r in rows)<=caps["rework"],"ledger exceeds approved budget")


def root(spec, *, history=False):
    """Caller must verify the native actor and, before any inputs, the actual dispatch window."""
    expected=TRUSTED.get(uuid(spec["issue_id"]))
    require(expected and spec["enabled"] is True,"no independently approved workspace handoff")
    name=spec["directory"]
    require(re.fullmatch(r"clou[1-9][0-9]*-[0-9]{4}",name) and
            name=="clou"+str(spec["issue_number"])+"-"+spec["episode"].replace("-",""),"foreign directory")
    folder=ROOT/name
    receipt=folder/"workspace.json"
    db=folder/"first-quota.sqlite3"
    for directory in (ROOT,folder):
        _stat(directory,True)
    for path in (receipt,db):
        _stat(path)
    _secure((ROOT,folder,receipt,db))
    raw=receipt.read_bytes()
    require(digest(raw)==expected,"untrusted handoff")
    handoff=load(raw)
    scope={k:spec[k] for k in ("workspace_id","project_id","issue_id","episode","version",
                                 "writer","writer_runtime","lead","directory","freeze")}
    require(handoff["schema"]=="fanren.workspace/v1" and handoff["root"]==str(ROOT)
            and canonical(handoff["scope"])==canonical(scope)
            and uuid(handoff["maintainer"]) not in (spec["writer"],spec["lead"],spec["reviewer"])
            and uuid(handoff["receipt_id"]) and re.fullmatch("[0-9a-f]{64}",handoff["reconciliation_sha256"]),
            "wrong handoff scope")
    if not history:
        require(handoff["old_writer_disabled"] is True and handoff["exclusive"] is True
                and handoff["in_flight"] is False and handoff["unknown"] is False
                and datetime.now(timezone.utc)<datetime.fromisoformat(handoff["valid_until"])
                <=datetime.fromisoformat(spec["valid_until"]), "unsettled or expired handoff")
        require(not (folder/"stop-new").exists() and not (folder/"stop-new").is_symlink(),"workspace paused")
    _ledger(db,spec,handoff,history)
    return ROOT
