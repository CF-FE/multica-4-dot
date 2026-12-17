"""One-off retirement of the incomplete 292e51d packages. Run under Win Python -IB."""
import json
import os
from hashlib import sha256
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path("D:/fanren-workspace/audio-speed-runtime")
OLD = {"0e308c80", "3d74d116", "3fae3071", "625f535e", "77759569", "7cb14d8a",
       "92b02e6e", "b962f1fc", "d12fced8", "db8179cf"}
CURRENT = "cdc291867ca9733e458d2aab86a99a5c418da9607e3b16ec9de03fa679570f9c"


def check(ok):
    if not ok:
        raise RuntimeError("retirement precondition failed")


def digest(data):
    return sha256(data).hexdigest()


def inventory(folder):
    check(folder.resolve() == folder and folder.is_dir())
    files = {}
    for path in folder.iterdir():
        check(path.is_file() and not path.is_symlink() and path.stat().st_nlink == 1)
        files[path.name] = digest(path.read_bytes())
    return files


def release(folder, prior=None):
    files = inventory(folder)
    complete = dict(files)
    if prior is not None:
        prefix = f"retired-292e51d/{folder.name}/"
        for name in prior.namelist():
            if name.startswith(prefix):
                entry = name[len(prefix):].removesuffix(".retired")
                check(entry in ("win_role.py", "win_assembly.py") and entry not in complete)
                complete[entry] = digest(prior.read(name))
        check("win_role.py" not in files and "win_role.py" in complete)
    check(digest(json.dumps(complete, sort_keys=True).encode()) == folder.name)
    return files


def snapshot():
    readers = ROOT/"role-readers"
    active = readers/CURRENT
    readonly, = readers.glob("c62ed591*")
    scopes = json.loads((active/"role_scopes.json").read_bytes())["episodes"]
    result = [release(active), release(readonly)]
    check(len(scopes) == 2)
    for issue in sorted(scopes):
        raw = subprocess.check_output([sys.executable, "-IB", "-X", "utf8", str(active/"role_reader.py"), issue],
                                      stdin=subprocess.DEVNULL, timeout=150)
        row = json.loads(raw)
        check(row["issue_id"] == issue and row["model_loaded"] is False and row["wav_written"] is False)
        result.append(digest(raw))
    return result


def idle():
    cmd = r"""$ErrorActionPreference='Stop';$ProgressPreference='SilentlyContinue'
    $pattern='role-readers|role_cast|win_role|win_assembly|audio_speed_bridge|audio_speed_supervisor|continue_episode|rerecord_cast|generate_custom_voice|cast_episode'
    if(Get-CimInstance Win32_Process | Where-Object {$_.ProcessId -ne $PID -and $_.CommandLine -match $pattern}){exit 1}
    if(Get-ScheduledTask | Where-Object {($_.Actions.Arguments -join ' ') -match 'role-readers|role_cast'}){exit 1}"""
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
                   stdin=subprocess.DEVNULL, check=True, timeout=30)
    jobs = {}
    claims = set()
    for episode in ("clou122-1107", "clou123-1108"):
        ledger = ROOT.parent/episode/"role-first-v1"
        for path in ledger.rglob("run.json"):
            terminal = json.loads(path.read_bytes())
            job = terminal["job"]
            check(job["finished_utc"] and job["own_job_active_processes_after"] == 0)
            key = (terminal["run_id"], terminal["api_action"])
            check(key not in jobs)
            jobs[key] = job["command"]
        for path in ledger.rglob("attempt.json"):
            claim = json.loads(path.read_bytes())
            key = (claim["ticket"]["run_id"], claim["job_id"])
            check(key not in claims and key in jobs and claim["worker_entry"] in jobs[key])
            claims.add(key)
    check(len(claims) == len(jobs) == 26)


def verify_zip(path, expected):
    with ZipFile(path) as z:
        check(len(expected) == len(z.namelist()) and set(expected) == set(z.namelist()))
        for name, sha in expected.items():
            check(digest(z.read(name)) == sha)


def main(apply):
    check(os.name == "nt" and ROOT.resolve() == ROOT)
    readers = ROOT/"role-readers"
    check(readers.resolve() == readers)
    folders = [p.parent for p in readers.glob("*/role_cast.py") if p.parent.name[:8] in OLD]
    preserved = {p.parent:release(p.parent) for p in readers.glob("*/role_cast.py") if p.parent not in folders}
    check(all(b"run_protected" in (p/"role_cast.py").read_bytes() for p in preserved))
    check(len(folders) == len(OLD) and {p.name[:8] for p in folders} == OLD)
    with ZipFile(ROOT/"retired-c123-readonly.zip") as prior:
        manifest = {p:release(p, prior) for p in folders}
    expected = {p.name+"/"+n+".retired": h for p,v in manifest.items() for n,h in v.items()}
    check(len(expected) == 71)
    idle()
    before = snapshot()
    print("baseline", before[2:], len(expected), flush=True)
    if not apply:
        return
    path = ROOT/"retired-role-cast-20261218.zip"
    with ZipFile(path, "x", ZIP_DEFLATED) as z:
        for folder, files in manifest.items():
            for name in files:
                z.write(folder/name, folder.name+"/"+name+".retired")
    verify_zip(path, expected)
    path.chmod(stat.S_IREAD)
    print("verified archive", digest(path.read_bytes()), flush=True)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        with ZipFile(path) as z:
            z.extractall(tmp)
        check(all(digest((Path(tmp)/name).read_bytes()) == h for name,h in expected.items()))
    idle()
    stage = Path(tempfile.mkdtemp(prefix="retire-stage-", dir=ROOT))
    moved = []
    try:
        for folder, files in manifest.items():
            check(inventory(folder) == files)
            folder.rename(stage/folder.name)
            moved.append(folder)
        check(snapshot() == before)
        check(all(release(p) == h for p, h in preserved.items()))
        verify_zip(path, expected)
        check(all(inventory(stage/p.name) == manifest[p] for p in moved))
    except BaseException:
        for folder in reversed(moved):
            (stage/folder.name).rename(folder)
        raise
    for folder in moved:
        current = stage/folder.name
        for name, sha in manifest[folder].items():
            check(digest((current/name).read_bytes()) == sha)
            (current/name).unlink()
        current.rmdir()
    stage.rmdir()
    check(all(not os.path.lexists(p) for p in folders))
    check(all(release(p) == h for p, h in preserved.items()))
    print("verified unchanged", before[2:], "retired", len(moved))


if __name__ == "__main__":
    check(sys.argv[1:] in ([], ["--apply"]))
    main(bool(sys.argv[1:]))
