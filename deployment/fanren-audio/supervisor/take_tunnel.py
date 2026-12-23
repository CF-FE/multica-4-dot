"""Fixed admin pipe client. Used only over the approved host-key-pinned SSH connection."""
import base64
import ctypes as c
from ctypes import wintypes as wt
import os
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from first_episode import digest,require,load,canonical,uuid
from trusted_take import server_identity,checked,kernel,api,H,D,P,B
from t001_native import write,read,PIPE,SERVICE
from first_workspace import ROOT,_stat

SID="S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911"


def inspect(pid):
    # Compare the actual service token, not the registration string alone.
    process=checked(kernel("OpenProcess",H,D,B,D)(0x1000,False,pid))
    token=H()
    text=wt.LPWSTR()
    try:
        checked(api("advapi32","OpenProcessToken",B,H,D,P)(process,8,c.byref(token)))
        buf=c.create_string_buffer(512)
        size=D()
        checked(api("advapi32","GetTokenInformation",B,H,D,P,D,P)(token,1,buf,len(buf),c.byref(size)))
        checked(api("advapi32","ConvertSidToStringSidW",B,P,P)(P.from_buffer(buf),c.byref(text)))
        require(text.value==SID,"wrong supervisor SID")
    finally:
        if text: kernel("LocalFree",P,P)(text)
        if token: kernel("CloseHandle",B,H)(token)
        kernel("CloseHandle",B,H)(process)
    folder=ROOT/"clou179-1201"
    path=folder/"first-quota.sqlite3"
    st=_stat(path)
    require([st.st_dev,st.st_ino]==[283561023,844424931227707]
            and not (folder/"stop-new").exists() and not (ROOT/"stop-new").exists()
            and not any(folder.glob(path.name+"-*")),"invalid ledger handoff")
    return dict(ledger=digest(path.read_bytes()),service_pid=pid,service_sid=SID,
                pending=(folder/"first-claim.pending.json").exists())


def attest_local(handle,process,service,run,key,seen):
    """Answer the service directly while its engine waits for a native client."""
    import time
    kind=key["kind"]
    require(kind==("writer" if not seen else "worker") and kind not in seen
            and set(key)=={"run","kind","client","service","nonce"}
            and key["run"]==run and key["service"]==service
            and type(key["client"]) is int and key["client"]>0
            and len(key["nonce"])==64 and bytes.fromhex(key["nonce"]).hex()==key["nonce"],
            "different native challenge")
    require(kernel("WaitForSingleObject",D,H,D)(process,0)==258 and
            kernel("GetProcessId",D,H)(process)==service and
            (HERE/"task").read_text()==run and (HERE/"started").read_text()==str(service)
            and not any((HERE/n).exists() for n in ("close","restored")),"service ended")
    server_identity(handle,key,run)
    image=c.create_unicode_buffer(32768)
    size=D(len(image))
    checked(kernel("QueryFullProcessImageNameW",B,H,D,P,P)(process,0,image,c.byref(size)))
    require(Path(image.value).resolve(strict=True)==HERE/"Take179.exe"
            and inspect(service)["service_sid"]==SID,"service changed")
    server_identity(handle,key,run)
    require(kernel("WaitForSingleObject",D,H,D)(process,0)==258,"service exited")
    path=HERE/("verified-"+kind+".json")
    with path.open("xb") as f:
        f.write(canonical(dict(key,issued=time.monotonic_ns())))
        f.flush()
        os.fsync(f.fileno())
    seen.add(kind)
    return key["nonce"]


def main(run):
    import msvcrt
    require(c.windll.shell32.IsUserAnAdmin() and os.environ["COMPUTERNAME"]=="DESKTOP-URC4GN2"
            and (HERE/"task").read_text().strip()==uuid(run),"wrong maintenance session")
    require(Path(sys.executable).resolve(strict=True)==HERE/"runtime/python.exe"
            and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and not (HERE/"close").exists(),"not the protected operator")
    with (HERE/"operator.pid").open("x",encoding="ascii") as proof:
        proof.write(run+" "+str(os.getpid()))
        proof.flush()
        os.fsync(proof.fileno())
    open_pipe=kernel("CreateFileW",H,wt.LPCWSTR,D,D,P,D,D,H)
    handle=open_pipe(PIPE+"operator",0x100003,0,None,3,0x100000,None)
    if handle==H(-1).value:
        raise c.WinError(c.get_last_error())
    server=D()
    checked(kernel("GetNamedPipeServerProcessId",B,H,P)(handle,c.byref(server)))
    server_identity(handle,dict(run=run,nonce="0"*64),run)
    process=checked(kernel("OpenProcess",H,D,B,D)(0x101000,False,server.value))
    try:
        with os.fdopen(msvcrt.open_osfhandle(handle,os.O_RDWR|os.O_BINARY),"r+b",buffering=0) as pipe:
            from contextlib import ExitStack
            import t001_paths
            with ExitStack() as stack:
                t001_paths.keep(stack,t001_paths.ROOT,outer=True)
                serve(pipe,handle,process,server,run)
    finally:
        kernel("CloseHandle",B,H)(process)


def serve(pipe,handle,process,server,run):
    seen=set()
    require(read(pipe)==dict(ready=run),"wrong service session")
    print(canonical(dict(ready=run,**inspect(server.value))).decode(),flush=True)
    while True:
        op,key=read(pipe)
        if op=="verify-local":
            write(pipe,attest_local(handle,process,server.value,run,key,seen))
            continue
        info=inspect(server.value) if op in ("lock","unlock","finished") else None
        print(base64.b64encode(canonical([op,key,info])).decode(),flush=True)
        data=sys.stdin.buffer.readline(65536)
        require(data.endswith(b"\n"),"maintenance disconnected")
        answer=load(base64.b64decode(data.strip(),validate=True))
        require(answer[0]==op,"different operator response")
        write(pipe,answer[1])
        if op=="returned":
            return


if __name__=="__main__":
    main(sys.argv[1])
