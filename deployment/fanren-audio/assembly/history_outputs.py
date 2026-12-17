"""Read only 2026-12-18 data snapshots. No script import, generation, decoding or release."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import stat
import sys
from zipfile import ZipFile

DELIVERIES = {
    "clou123-1108/delivery-v2": "7d0b09d100aa03d6d8f2c5169abd31fb723f6c521cf23767048e2448786ff332",
    "clou124-1109/delivery-v2": "283989008696c33c496aceaeaf0142be551286e6ae91d5bee0ec7685bfcf38f7",
    "clou124-1109/delivery-v2-final": "5adfea9f604249b2a99107eb32ce8562228b2b885c9d9ab7c1f069f213d81cac",
}
PARTIAL = {
    "clou121-1106": "27040ac10c67ef848162afc81348733c074a89e28011ddf69730638b0efb0041",
    "clou125-1110": "c01f3dca7659df79da8e24375582877c74de0fa972fabfd2cd19b4e9d4181b40",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(root,path):
    require(path.is_relative_to(root) and path.resolve(strict=True)==path
            and not any(getattr(p.lstat(),"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        for p in (path,*path.parents)), "redirected or foreign evidence")
    return path.read_bytes()


def digest(data):
    return sha256(data).hexdigest()


def delivery(folder,expected):
    raw = read(folder,folder/"recovery-index.json")
    require(digest(raw)==expected,"changed recovery index")
    data = json.loads(raw)

    def verified(item):
        raw = read(folder.parent,folder.parent/item["path"])
        require(digest(raw)==item["sha256"] and len(raw)==item["bytes"],"changed artifact")
        return raw

    for item in (*data["inputs"].values(),*data["support"].values()):
        verified(item)
    archive = verified(data["archive"])
    require(set(data["files"])=={"mp3","srt","png"},"unexpected deliverables")
    files = {Path(v["path"]).relative_to(folder.name).as_posix():verified(v) for v in data["files"].values()}
    with ZipFile(BytesIO(archive)) as z:
        require(sorted(z.namelist())==sorted(files) and len(files)==3,"archive contents changed")
        for name,raw in files.items():
            require(z.getinfo(name).file_size==len(raw) and z.read(name)==raw,"archive member differs")
    return dict(archive_sha256=digest(archive),slots=data["slots"],verified_files=len(files))


def partial(folder,expected):
    # A new file also causes drift. Investigate it without rewriting the historical baseline.
    refs = {p.relative_to(folder).as_posix():digest(read(folder,p)) for p in folder.rglob("*")
            if p.is_file() and p.relative_to(folder).parts[0]!="tools"
            and p.suffix in (".wav",".json",".jsonl",".tsv",".md",".png")}
    require(digest(json.dumps(refs,sort_keys=True).encode())==expected,"snapshot changed")
    if folder.name=="clou121-1106":
        index=json.loads(read(folder,folder/"assembly-prep-v1-49/audio-index.json"))
        for item in index["pieces"]:
            require(digest(read(folder,Path(item["path"])))==item["sha256"],"changed assembly piece")
        return dict(records=len(refs),indexed=len(index["pieces"]),gaps=[g["turn"] for g in index["unresolved"]])
    count=failed=0
    for path in folder.glob("cast-retake-*/**/run.json"):
        run=json.loads(read(folder,path))
        raw=read(folder,path.with_name("request.json"))
        req=json.loads(raw)
        require(run["job"]["own_job_active_processes_after"]==0 and digest(raw)==run["request_sha256"]
                and req["run_id"]==run["run_id"] and req["api_action"]==run["api_action"],"run mismatch")
        if run["job"]["actual_exit_code"]==2:
            require(not path.with_name("wave.json").exists() and not any(path.parent.glob("*.wav")),
                    "unexpected output after failed run")
            failed+=1
            continue
        wav=json.loads(read(folder,path.with_name("wave.json")))
        require(run["api_action"]==wav["api_action"] and run["job"]["actual_exit_code"]==0
                and Path(req["output"])==Path(wav["path"])
                and digest(read(folder,Path(wav["path"])))==wav["sha256"], "retake mismatch")
        count+=1
    require(failed==1 and count==5,"retake count changed")
    return dict(records=len(refs),verified_retakes=count,failed_runs=failed,delivery="not_verified")


def check(root):
    return {**{k:delivery(root/k,h) for k,h in DELIVERIES.items()},
            **{k:partial(root/k,h) for k,h in PARTIAL.items()}}


if __name__=="__main__":
    require(sys.argv[1:]==["check"],"read-only check required")
    print(json.dumps(check(Path("D:/fanren-workspace"))))
