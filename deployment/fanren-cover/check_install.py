"""Simulate a stop, rollback and re-enable with real release bytes and no business data."""
from pathlib import Path
import json
import sqlite3
import tempfile
import sys
from hashlib import sha256

sys.path.insert(0,str(Path(__file__).resolve().parent))
import install

with tempfile.TemporaryDirectory() as temp:
    original=install.ROOT
    root=Path(temp).resolve()
    for filename,backup,target in [
        (original/"run","original-run",root/"run"),
        (install.SCRIPT,"original-registrar.py",root/"cover_outcome.py"),
    ]:
        saved=original/"cover"/backup
        target.write_bytes((saved if saved.is_file() else filename).read_bytes())
    install.ROOT=root
    install.COVER=root/"cover"
    install.SCRIPT=root/"cover_outcome.py"
    with sqlite3.connect(root/"source.sqlite3") as db:
        db.executescript("CREATE TABLE outbox(receipt);CREATE TABLE fanren_outcome_outbox(receipt);")
    initial=[install.sha(root/"run"),install.sha(install.SCRIPT)]
    for action in ("stage","enable","verify","enable","stop-new","rollback"):
        install.deploy(action)
    assert [install.sha(root/"run"),install.sha(install.SCRIPT)]==initial
    assert not json.loads((root/"cover/policy.json").read_bytes())["enabled"]
    install.deploy("enable")
    assert (root/"cover/slots.sqlite3").exists()
    print("isolated install, repeated enable and rollback OK")
