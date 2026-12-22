"""Offline Windows maintenance only. The reviewed issuer pins one canonical packet.

The issuer independently verifies original authorization, history, current
stops and exclusive custody before issuing AND invoking. No worker-supplied
path, live approval, automatic enrollment or retry. Keep the root marker
even after interruption. A missing ledger is never a reason to initialize.
"""
from contextlib import closing
from datetime import datetime, timezone
import os
import re
import sqlite3
import sys

if __name__ == "__main__":
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from first_episode import canonical, digest, load, require, uuid
import first_handoff
import first_quota
import first_release
import first_workspace as ws
import voice_catalog

PIN = None  # replaced only in an independently approved one-time maintenance release


def envelope(approval, review, receipt_id, reconciliation_sha256):
    base = first_release.baseline()
    scope = voice_catalog.scope(base)
    frozen = dict(scope, source_sha256=base["tsv"]["sha256"],
                  spoken_sha256=base["spoken"]["sha256"], map_sha256=base["mapping"]["sha256"],
                  execution_id=base["freeze_execution"])
    roles = base["roles_binding"]
    scope.update(directory=base["directory"], freeze=dict(file="freeze.json", sha256=digest(canonical(frozen))),
                 **{k:roles[k] for k in ("writer","writer_runtime","lead")})
    maintainer = uuid(base["catalog_writer"])
    reviewer = uuid(first_handoff.REVIEWER)
    require(len({uuid(approval),uuid(review),uuid(receipt_id)})==3
            and len({maintainer,reviewer,scope["writer"],scope["lead"]})==4, "identity collision")
    require(re.fullmatch("[0-9a-f]{64}",reconciliation_sha256)
            and reconciliation_sha256!="0"*64, "missing reconciliation")
    first_quota.validate_limits(base["limits"])
    return dict(schema="fanren.first-commission/v1", scope=scope, root=str(ws.ROOT),
                maintainer=maintainer, reviewer=reviewer, approval=approval, review=review,
                receipt_id=receipt_id, reconciliation_sha256=reconciliation_sha256,
                limits=base["limits"], valid_until=base["valid_until"],
                old_writer_disabled=True, exclusive=True, history_continuous=True,
                prior_authorized_debits=False, in_flight=False, pending=False, prior_uses=0,
                unknown=False, execution_permitted=False)


def _operator():
    require(os.name=="nt" and sys.flags.isolated and sys.dont_write_bytecode
            and not any(os.environ.get(k) for k in ("MULTICA_AGENT_ID","MULTICA_TASK_ID",
                        "MULTICA_TOKEN","MULTICA_TASK_ENV_FILE")), "isolated maintainer required")
    import ctypes
    require(ctypes.windll.shell32.IsUserAnAdmin()==1, "elevated maintainer required")


def _new(path, data):
    with path.open("xb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    return ws._stat(path)


def commission(raw):
    _operator()
    require(PIN and digest(raw)==PIN, "no exact approved maintenance packet")
    doc=load(raw)
    expected=envelope(*(doc[k] for k in ("approval","review","receipt_id","reconciliation_sha256")))
    require(canonical(expected)==raw, "changed commission terms")
    scope=doc["scope"]
    root=ws.ROOT
    folder=root/scope["directory"]
    marker=root/("commission-"+scope["issue_id"]+".json")
    require(scope["issue_id"] not in ws.TRUSTED and not os.path.lexists(folder)
            and not os.path.lexists(root/"stop-new"), "already commissioned or stopped")
    ws._stat(root,True)
    ws._secure((root,))
    require(datetime.now(timezone.utc)<datetime.fromisoformat(doc["valid_until"]), "expired")
    _new(marker,raw)  # The first durable effect consumes the one shot, even on failure.
    folder.mkdir()  # inherit only the independently verified parent DACL
    ws._stat(folder,True)
    stop=folder/"stop-new"
    _new(stop,b"Pending independent acceptance. No production.\n")
    path=folder/"first-quota.sqlite3"
    info=_new(path,b"")
    ws._secure((root,marker,folder,stop,path))
    first_quota._sidecars(path,True)
    with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,timeout=0)) as db:
        db.execute("BEGIN EXCLUSIVE")
        require(not db.execute("SELECT 1 FROM sqlite_master").fetchone(),"not a new database")
        first_quota._schema(db)
        db.commit()
    require(os.path.samestat(info,ws._stat(path)) and info.st_ino, "ledger replaced")
    handoff=dict(doc,schema="fanren.workspace/v1",prior_count=0,prior_sha256=digest(canonical([])),
                 ledger_id=[info.st_dev,info.st_ino],commission_sha256=PIN)
    note=canonical(handoff)
    receipt=folder/"workspace.json"
    _new(receipt,note)
    ws._secure((root,marker,folder,stop,path,receipt))
    require(receipt.read_bytes()==note and marker.read_bytes()==raw and stop.is_file(),"incomplete handoff")
    ws._ledger(path,scope,handoff,history=True)
    return dict(receipt_id=doc["receipt_id"],workspace_sha256=digest(note),
                ledger_id=handoff["ledger_id"],execution_permitted=False)


if __name__=="__main__":
    require(len(sys.argv)==1, "stdin only")
    print(canonical(commission(sys.stdin.buffer.read(8193))).decode())
