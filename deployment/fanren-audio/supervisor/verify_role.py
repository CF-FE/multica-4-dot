"""One native 179 identity check. No claim, input, receipt file access or media."""
import base64
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sys
from ctypes import wintypes

PIPE = r"\\.\pipe\Multica179.Identity.v1"
ROLES = {"5e95d31e-f625-4197-be12-71920608e4ed":"writer",
         "3ecb3d77-80eb-41f6-9e0f-ca80e67fdf66":"reader"}


def require(ok):
    if not ok:
        raise ValueError("unverified role connection")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def check(pin):
    root = Path(__file__).resolve().parent
    require(sys.platform=="win32" and sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode)
    files = {p.name:sha(p.read_bytes()) for p in root.iterdir()
             if p.is_file() and p.resolve()==p and p.stat().st_nlink==1}
    require(len(files)==len(list(root.iterdir())) and root.name=="role-179-"+pin[:16]
            and sha(json.dumps(files,sort_keys=True,separators=(",",":")).encode())==pin)
    sys.path.insert(0,str(root))
    import run_scope, guard_writer, msvcrt
    ctx = run_scope.identity(Path.cwd(),os.environ)
    require(ctx["issue_id"]=="01a29102-9ef6-7976-830f-79c2f0d475af"
            and ctx["workspace_id"]=="e25be43b-82b6-419d-9085-bb5c5700b1af")
    role=ROLES[ctx["agent_id"]]
    ctx["temp"]=run_scope.scratch(ctx["cwd"])
    run_scope.check_run(ctx,run_scope.native(ctx,"issue","runs",ctx["issue_id"],"--active"))
    create=ctypes.WinDLL("kernel32",use_last_error=True).CreateFileW
    create.restype=wintypes.HANDLE
    create.argtypes=(wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                     wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE)
    # Read/write data only, SQOS anonymous. The service never receives a native token.
    handle=create(PIPE,0x100003,0,None,3,0x100000,None)
    if handle==wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    with os.fdopen(msvcrt.open_osfhandle(handle,os.O_RDWR|os.O_BINARY),"r+b",buffering=0) as pipe:
        nonce=pipe.read(64).decode("ascii")
        require(len(nonce)==64 and len(bytes.fromhex(nonce))==32)
        task,token=guard_writer.native_identity()
        require(task==ctx["id"])
        body=dict(task=task,mode="supervisor_identity",nonce=nonce,role=role)
        result=guard_writer.request(token,body)
        msg=result["message"].encode("ascii")
        wire=base64.b64encode(msg)+b"."+result["signature"].encode("ascii")+b"\n"
        require(pipe.write(wire)==len(wire))
        reply=pipe.read(300).decode("ascii").split()
        require(reply==[task,ctx["agent_id"],role,msg.decode().splitlines()[-1],sha(msg),"identity-only"])
        pipe.write(b"1")
        return dict(task=task,role=role,verified_sha256=sha(msg),execution_permitted=False)


if __name__=="__main__":
    try:
        print(json.dumps(check(sys.argv[1])))
    except Exception as error:
        print(json.dumps(dict(status="unconfirmed",error=type(error).__name__,winerror=getattr(error,"winerror",None))))
        sys.exit(2)
