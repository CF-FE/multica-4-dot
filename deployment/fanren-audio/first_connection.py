"""Read-only Mac/Win comparison under the existing scheduler. No relay or Run token."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from hashlib import sha256

HERE=Path(__file__).resolve().parent
if __name__=="__main__":
    sys.path.insert(0,str(HERE))
import role_window as w
from role_window import require

FILES=("first_connection.py","role_window.py","first-179.json")
BASE="c35414bc88839d73cc1ef5a5ebbfd24d1c054273dd251d9995bb8fdee3eea9a9"
STOP=Path("C:/ProgramData/Multica179Ledger/clou179-1201/stop-new")


def release():
    hashes={}
    for name in FILES:
        path=HERE/name
        require(path.is_file() and path.resolve()==path and path.stat().st_nlink==1,"unsafe reader")
        hashes[name]=sha256(path.read_bytes()).hexdigest()
    require(hashes["first-179.json"]==BASE,"scope drift")
    return sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest()


def reader(spec):
    cli=str(Path.home()/".multica/bin/multica.exe") if os.name=="nt" else "multica"
    def read(*args):
        return json.loads(subprocess.check_output([cli,"--workspace-id",spec["workspace_id"],
                          *args,"--output","json"],timeout=10,stderr=subprocess.DEVNULL))
    require(read("user","profile","get")["id"]==spec["catalog_writer"],"unknown maintenance identity")
    return read


def scope(spec):
    return {k:spec[k] for k in ("workspace_id","project_id","issue_id","writer","valid_until")}


def observe(spec,request,read):
    require(request["scope"]==scope(spec) and request["release"]==release()
            and spec["enabled"] is False and spec["issue_id"]==w.FIRST_ISSUE
            and re.fullmatch("[a-f0-9]{64}",request["nonce"]), "wrong observation")
    index=request["index"]
    binding=dict(workspace_id=spec["workspace_id"],project_id=spec["project_id"],owner_id=spec["writer"])
    rows,owners=w.snapshot(read,binding,progress=lambda _:index)
    held=[g[i]["issue_id"] for g,e in owners.values() for i in g.keys()-e.keys()]
    return dict(nonce=request["nonce"],release=release(),scope=scope(spec),visible=len(rows),
                total=index["total"],progress=index["progress"],owners=len(owners),
                visible_sha256=index["visible_sha256"],unreturned=len(held),
                target_unreturned=held.count(spec["issue_id"]),execution_permitted=False)


def verify(request,report,result,elapsed):
    expected={k:request[k] for k in ("nonce","scope","release")}
    expected.update({k:result[k] for k in ("visible","total","progress","owners","visible_sha256",
                    "unreturned","target_unreturned","execution_permitted")})
    require(0<=elapsed<=20 and json.dumps(report,sort_keys=True)==json.dumps(expected,sort_keys=True)
            and result["execution_permitted"] is False,"stale or different Win snapshot")


def compare(spec,index,result):
    cfg=json.loads((Path.home()/".config/decision-service/fanren-cover/audio-speed-bridge/audio-speed-bridge.json").read_bytes())
    host,python=cfg["ssh_host"],cfg["win_python"]
    require(re.fullmatch(r"[a-zA-Z0-9_][\w.@:-]*",host) and
            re.fullmatch(r"[A-Za-z]:\\[\w.\\ -]+\\python\.exe",python,re.I),"untrusted helper")
    pin=release()
    request=dict(nonce=secrets.token_hex(32),scope=scope(spec),index=index,release=pin)
    path="C:/Program Files/MulticaSchedule-"+pin[:16]+"/first_connection.py"
    # SSH pins the host; the fixed path is in the protected maintenance tree.
    start=time.monotonic()
    raw=subprocess.check_output(["/usr/bin/ssh","-T","-oBatchMode=yes","-oStrictHostKeyChecking=yes",
        "-oConnectTimeout=5","-oForwardAgent=no","-oClearAllForwardings=yes",host,
        '"'+python+'" -IBS "'+path+'"'],input=json.dumps(request).encode(),timeout=20)
    require(len(raw)<2048,"oversized reply")
    verify(request,json.loads(raw),result,time.monotonic()-start)


if __name__=="__main__":
    require(sys.flags.isolated and sys.flags.dont_write_bytecode and len(sys.argv)==1 and
            not any(os.getenv(k) for k in ("MULTICA_AGENT_ID","MULTICA_TASK_ID","MULTICA_TOKEN",
                                          "MULTICA_TASK_ENV_FILE")),"isolated maintenance only")
    release()
    spec=json.loads((HERE/"first-179.json").read_bytes())
    spec.update(spec["roles_binding"])
    read=reader(spec)
    if os.name=="nt":
        from datetime import datetime,timezone
        require(datetime.now(timezone.utc)<datetime.fromisoformat(spec["valid_until"]) and
                STOP.is_file() and STOP.resolve()==STOP,"expired or stop marker missing")
        info=observe(spec,json.loads(sys.stdin.buffer.read(4096)),read)
        require(STOP.is_file(),"stop marker changed")
    else:
        import first_readiness
        info=first_readiness.checked_schedule(spec,read,peer=compare)
    print(json.dumps(info,sort_keys=True))
