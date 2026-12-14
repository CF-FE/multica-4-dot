"""Run the installed-code migration against disposable ledgers and old delivery state only."""
import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parent))
import install

host = install.ROOT
with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp).resolve()
    for name in (*install.ORIGINAL,*install.DEPS):
        backup = host/"production"/("original-"+name)
        p = root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes((backup if name in install.ORIGINAL and backup.exists() else host/name).read_bytes())
    policy = json.loads((host/"cover/policy.json").read_bytes())
    (root/"cover/policy.json").write_text(json.dumps(policy))
    scope = dict(project_id=policy["project"],workspace_id=policy["workspace"])
    (root/"pilot.json").write_text(json.dumps(dict(scope,lead_id=policy["lead"])))
    with sqlite3.connect(root/"source.sqlite3") as db:
        db.executescript("""CREATE TABLE outbox(receipt); CREATE TABLE fanren_outcome_outbox(receipt);
        CREATE TABLE fanren_outcome_units(id,snapshot,prepare);
""")
        ids = {}
        for scene in ("audio.targeted-rework","cover.internal_review","video"):
            ids[scene]=str(uuid4())
            db.execute("INSERT INTO fanren_outcome_units VALUES (?,?,'{}')",
                       (ids[scene],json.dumps(dict(scope,scene=scene,sample_kind="natural"))))
        db.execute("INSERT INTO outbox VALUES (NULL)")
    sys.path.insert(0,str(root/"cover"))
    import cycle as legacy
    ledger = root/"cover/slots.sqlite3"
    old = legacy.Slots(ledger)
    source = ids["cover.internal_review"]
    old.reserve(source,"grant",1,"original",None,{"v":1})
    assert old.sending(source,{"v":1})
    old.posted(source,"comment")
    assert old.claim(source,"comment","designer-run")
    before = {n:(root/n).read_bytes() for n in install.ORIGINAL}
    stage = install.deploy(root,"stage")
    assert stage["active"]=="legacy" and stage["audio"]==stage["cover"]==stage["skipped"]==1
    try:
        install.deploy(root,"enable")
    except ValueError as exc:
        assert "pending" in str(exc)
    else:
        raise AssertionError("pending receipt allowed")
    with sqlite3.connect(root/"source.sqlite3") as db:
        db.execute("UPDATE outbox SET receipt='{}'")
    for action in ("stage","enable","enable","verify"):
        result=install.deploy(root,action)
    release = root/"production"/result["active"]
    # Exercise imports from the staged package before substituting test adapters.
    for mode in ("audio", "cover"):
        subprocess.run([sys.executable, "-IB", release/"production_cycle/entry.py", mode, "--help"],
                       env={}, check=True, stdout=subprocess.DEVNULL)
    spec = importlib.util
    module_spec = spec.spec_from_file_location("new_cycle",release/"fanren-cover/cycle.py")
    mod=spec.module_from_spec(module_spec)
    module_spec.loader.exec_module(mod)
    new=mod.Slots(ledger)
    assert not new.claim(source,"comment","second-run")
    files={"original":{"sha256":"new"}}
    new.finish(source,"designer-run","delivery",files)
    new.returned(source,"return")
    # Use the actual launcher hook with a fake registrar and a recording subprocess.
    hook=(root/"run").read_text().split("# Keep the original command",1)[1]
    hook=hook[hook.index('if [ "${FANREN_CYCLE_INNER'):]
    hook=hook.split("\nfi\n",1)[0]+"\nfi\n"
    sandbox=root/"stub"
    sandbox.mkdir()
    (sandbox/"production").mkdir()
    (sandbox/"production/active").write_text(result["active"]+"\n")
    for file,body in {
        "audio-cycle":"exit 99",
        "run":'cat; exit "$RC"',
        "record":'echo "$@" >> "$root/observed"',
        "hook":hook}.items():
        p=sandbox/file
        p.write_text("#!/bin/sh\nset -eu\n"+body+"\n")
        p.chmod(0o700)
    env=dict(root=str(sandbox),python=str(sandbox/"record"),MULTICA_TASK_ID="run",PATH="/usr/bin:/bin")
    for args,rc in [(["record",source],0),(["pilot-observe",source],0),
                    (["pilot-flush",source],0),(["flush","--registration-id",source],0),
                    (["record",source],7)]:
        r=subprocess.run([sandbox/"hook",*args],input=b"original",env=dict(env,RC=str(rc)),capture_output=True)
        assert r.returncode==rc and r.stdout==b"original",(r.returncode,r.stderr)
    calls=(sandbox/"observed").read_text().splitlines()
    assert len(calls)==4 and all(line.endswith("after "+source) for line in calls)
    # Execute actual isolated entry with recording adapters. No model, token, or real project.
    fixture=root/"fixture"/"candidate"
    for folder in ("fanren-audio","fanren-cover"):
        (fixture/folder).mkdir(parents=True)
    ep=fixture/"production_cycle/entry.py"
    shutil.copytree(release/"production_cycle", ep.parent)
    (fixture/"fanren-audio/audio_cycle.py").write_text(
        'import sys,os\ndef main(root):\n    assert os.environ["FANREN_CYCLE_INNER"]=="1"\n    print("audio",*sys.argv[1:])')
    (fixture/"fanren-cover/cover_cycle.py").write_text(
        'import sys\ndef cli(root): print("cover",*sys.argv[1:])')
    for scene, mode in [("audio.targeted-rework","audio"), ("cover.internal_review","cover"),("video",None)]:
        out=subprocess.check_output([sys.executable,"-I","-B",ep,"after",ids[scene]],env={},text=True)
        assert out.strip()==(f"{mode} after {ids[scene]}" if mode else "")
    for action in ("rollback","rollback"):
        assert install.deploy(root,action)["active"]=="legacy"
    assert old.get(source)["returned"]=="return" and old.get(source)["state"]=="delivered"
    assert {n:(root/n).read_bytes() for n in install.ORIGINAL}==before
    previous = host/"production"/install.PREVIOUS.decode().strip()
    if previous.is_dir():
        shutil.copytree(previous,root/"production"/previous.name)
        for action,expected in [("stage","legacy"),("enable",release.name),
                                ("rollback",previous.name),("restore-previous",previous.name),
                                ("audit",previous.name),("enable",release.name)]:
            assert install.deploy(root,action)["active"] == expected
            assert old.get(source)["returned"] == "return"
        print("PASS adjacent rollback", previous.name, "and re-enable")
    print("PASS stage, pending block, atomic enable, old claim -> new finish, 4 hooks, scoped entry, failure passthrough, rollback")
