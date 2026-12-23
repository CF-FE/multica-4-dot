"""One signed T001 projection in the original writer's Windows process. No recording entry."""
import base64
import ctypes
from ctypes import wintypes as wt
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SLOT = "T001_000_089"
APPROVAL = "01a29c96-2588-7175-ab78-545976a11ce4"
TARGET = "ac94716d3015cdc24e3c031adbca990d5aa88293f4dc4cd1c7e62d08744f9450"
BINDING = "f88b527261801419bf8b2626f1467f3c3ed433c4629d28f5ae96c41d0fca7002"


def trusted(pin):
    sha=lambda b:hashlib.sha256(b).hexdigest()
    files={p.name:sha(p.read_bytes()) for p in HERE.iterdir() if p.is_file()
           and p.resolve()==p and p.stat().st_nlink==1}
    if not (os.name=="nt" and sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
            and HERE==Path("C:/Program Files")/("MulticaPlan-"+pin[:16])
            and len(files)==len(list(HERE.iterdir()))
            and sha(json.dumps(files,sort_keys=True).encode())==pin):
        raise PermissionError("wrong planner")
    sys.path.insert(0,str(HERE))


def inputs():
    from first_episode import canonical, digest, load, require
    spec=load((HERE/"input.json").read_bytes())
    require(spec["enabled"] is False and digest(canonical(dict(spec,enabled=True)))==TARGET
            and spec["dispatch_pins"][SLOT]==BINDING,"unsigned input")
    return spec


def projection(spec,folder,run,guard):
    import first_cast as fc, first_reference as ref, first_pair, role_source
    from first_episode import asset, compile_turns, load, role_group, require, digest, canonical
    require(spec["enabled"] is False and digest(canonical(dict(spec,enabled=True)))==TARGET,
            "different signed input")
    rows,speakers=compile_turns(spec,folder)
    speaker=rows["001"]["speaker"]
    contract=spec["contracts"][speaker]
    raw=asset(folder,contract)
    voice=load(raw)
    turns=speakers[speaker]
    group=role_group(spec,rows,turns,contract,voice,{})
    require(voice["character_id"]=="NARRATOR" and group["first"]==SLOT,"wrong first turn")
    wav=asset(folder,voice["reference"])
    base=ref.compile_base(voice,folder,spec["base_approvals"]["NARRATOR"],wav,
                          ["P"+t["turn"] for t,_ in turns])
    material=asset(folder,base["original"])
    fixed=dict(base,reference_bytes=wav,reference_text=ref.verify_material(base,material,wav))
    profile=dict(episode=spec["episode"],directory=spec["directory"],version=spec["version"],
                 source_sha256=spec["tsv"]["sha256"],freeze_sha256=spec["freeze"]["sha256"],
                 groups={"NARRATOR":group},grant={"id":spec["grant_id"]})
    binding=fc.binding(dict(workspace_id=spec["workspace_id"],project_id=spec["project_id"],
                            episodes={spec["issue_id"]:profile}),SLOT)
    require(fc.slot_pin(binding)==BINDING,"wrong slot inputs")

    class Projection:
        # Only immutable planning primitives. No Cast constructor, writable runtime or ledger.
        claim_subject=fc.role_cast.Cast.claim_subject
        action_key=fc.EpisodeCast.action_key
        plan_generation=fc.role_cast.Cast.plan_generation
        slot,turn,part,recording_action=SLOT,"001",None,"recording.produce"
        def clock(self):
            return datetime.now(timezone.utc)
        def voice_anchor(self):
            return contract["file"],contract["sha256"]
        def pace_context(self):
            import first_direction as direction
            return direction.context(asset(HERE,dict(file="project-policy.json",sha256=direction.POLICY_PIN)))
        def pin(self,controls,path,anchor):
            require(path==folder/contract["file"] and digest(raw)==anchor,"different anchor")
            return raw

    item=Projection()
    item.spec,item.binding,item.execution,item.root,item.entry=spec,binding,dict(run_id=run),folder,HERE/"first_cast.py"
    episode=SimpleNamespace(SCOPE=profile,engine=role_source,
                            ROLES={speaker:dict(character_id="NARRATOR",instruct=voice["instruct"],base=base)})
    ctx=SimpleNamespace(rows=rows,model_path=voice["model_path"],base=fixed,core=item,controls=None)
    claim={}
    subject=fc.role_cast.Cast.native_job(item,(episode,ctx),claim,plan_new=True,plan_only=True)
    plan={"recording.claim":[item.claim_subject()],"recording.produce":[subject],"execution_permitted":False}
    answer=first_pair.observe_subjects(item,guard,plan)
    answer.update(subjects=plan,plan_sha256=digest(canonical(claim["generation_plan"])))
    return answer


def line(pipe):
    raw=pipe.readline(512)
    if not raw.endswith(b"\n"):
        raise IOError("incomplete response")
    return raw[:-1].decode("ascii")


def allow_exit_query(k):
    """Only this short-lived client process. No token, memory, terminate or child rights."""
    class Trustee(ctypes.Structure):
        _fields_=[("multiple",wt.LPVOID),("op",wt.DWORD),("form",wt.DWORD),
                  ("kind",wt.DWORD),("sid",wt.LPVOID)]
    class Access(ctypes.Structure):
        _fields_=[("mask",wt.DWORD),("mode",wt.DWORD),("inherit",wt.DWORD),("who",Trustee)]
    adv=ctypes.WinDLL("advapi32",use_last_error=True)
    sid,old,desc,new=(wt.LPVOID() for _ in range(4))
    ref=ctypes.byref
    process=wt.HANDLE(-1)
    service="S-1-5-80-2727810193-2892911219-2407104423-3165384495-1911231911"
    try:
        if not adv.ConvertStringSidToSidW(ctypes.c_wchar_p(service),ref(sid)):
            raise ctypes.WinError(ctypes.get_last_error())
        # SE_KERNEL_OBJECT, DACL_SECURITY_INFORMATION. Preserve the existing DACL.
        if adv.GetSecurityInfo(process,6,4,None,None,ref(old),None,ref(desc)) or not old.value:
            raise PermissionError("no client process ACL")
        entry=Access(0x101000,1,0,Trustee(None,0,0,0,sid))
        if (adv.SetEntriesInAclW(1,ref(entry),old,ref(new)) or
                adv.SetSecurityInfo(process,6,4,None,None,new,None)):
            raise PermissionError("no exit query access")
    finally:
        for ptr in (sid,desc,new):
            if ptr.value:
                k.LocalFree(ptr)


def planner(task,window,request_hash):
    import guard_writer as guard, msvcrt, run_scope
    from first_episode import canonical,digest,require
    spec=inputs()
    ctx=run_scope.identity(Path.cwd(),os.environ)
    require(ctx["id"]==task and ctx["issue_id"]==spec["issue_id"] and ctx["agent_id"]==spec["writer"]
            and ctx["workspace_id"]==spec["workspace_id"],"different Run")
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    create=k.CreateFileW
    create.restype=wt.HANDLE
    create.argtypes=(wt.LPCWSTR,wt.DWORD,wt.DWORD,wt.LPVOID,wt.DWORD,wt.DWORD,wt.HANDLE)
    handle=create(r"\\.\pipe\Multica179.Identity.v1",0x100003,0,None,3,0x100000,None)
    require(handle!=wt.HANDLE(-1).value,"no supervisor")
    with os.fdopen(msvcrt.open_osfhandle(handle,os.O_RDWR|os.O_BINARY),"r+b",buffering=0) as pipe:
        nonce=pipe.read(64).decode("ascii")
        current,token=guard.native_identity()
        require(len(nonce)==64 and current==task,"different task")
        proof=guard.request(token,dict(mode="supervisor_identity",role="writer",task=task,nonce=nonce))
        wire=base64.b64encode(proof["message"].encode("ascii"))+b"."+proof["signature"].encode("ascii")+b"\n"
        require(pipe.write(wire)==len(wire),"incomplete identity")
        name=line(pipe)
        require(name.startswith("Global\\Multica179-"),"wrong Job")
        k.OpenJobObjectW.restype=wt.HANDLE
        job=k.OpenJobObjectW(1,False,ctypes.c_wchar_p(name))
        require(job and k.AssignProcessToJobObject(wt.HANDLE(job),wt.HANDLE(-1)),"Job assignment")
        k.CloseHandle(wt.HANDLE(job))
        allow_exit_query(k)
        pipe.write(request_hash.encode("ascii")+b"\n")
        require(line(pipe)=="plan-only","unconfirmed Job")
        folder=Path.home()/".multica/integrations"/("first-supply-"+spec["issue_id"]+"-v2")
        result=projection(spec,folder,task,guard)
        result.update(run=task,window=window,request=request_hash,pid=os.getpid())
        raw=canonical(result)
        require(len(raw)<4096,"oversized return")
        pipe.write(digest(raw).encode("ascii")+b"\n")
        sys.stdout.buffer.write(raw)


if __name__=="__main__":
    try:
        trusted(sys.argv[1])
        planner(*sys.argv[2:])
    except Exception as exc:
        print(type(exc).__name__,getattr(exc,"winerror",None),file=sys.stderr)
        sys.exit(2)
