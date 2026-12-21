"""Offline, single-assignment receipt for disabled contract hashes. No asset payload."""
from datetime import datetime, timezone
import os
from pathlib import Path
import platform
import re
import stat
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from first_episode import canonical, digest, load, require
from first_release import baseline
from voice_readback import package

# Approved batch bytes and opaque role keys are pinned outside the incoming document.
BATCH = "f2be5ce334874ee2e9e6d6263684f57c2ba70290175f5523d6f7686cdd8a9d77"
APPROVAL = "8022fc406fdf4a8995246cfc8ebfc44d7d88f0197c3e85e42de8bd2dc16290eb"
FREEZE = "01a298ba-a6bd-71fe-9799-f7503e4a2e68"
ROLE_KEYS = "c6d9b8df4d3cfc39c4d684db3dd8598ca586c498f9f46682fe8ea9d082e178f9"
RECEIPT_SHA256 = "b36685295d109cb6596364cb55865ff8a54fa952fd518588aca1a3066ee599d7"
REVISION = "v2-contracts-r1"
LIMIT = 8192


def hash_value(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "invalid digest")
    return value


def envelope(spec, entries):
    require(spec["enabled"] is False and len(entries)==spec["roles"]
            and digest(canonical(sorted(entries)))==ROLE_KEYS, "role set changed")
    for value in entries.values():
        hash_value(value)
    require("0"*64 not in entries.values() and len(set(entries.values()))==len(entries),
            "zero or reused role digest")
    return dict(revision=REVISION, schema="fanren.disabled-contract-digests/v1",
                scope={k:spec[k] for k in ("workspace_id","project_id","issue_id","episode","version")},
                register=spec["voice_register"], batch_sha256=BATCH, approval_sha256=APPROVAL,
                freeze_execution=spec["freeze_execution"], freeze_comment=FREEZE,
                turns=spec["count"], pilots=len(spec["pilot_turns"]), entries=entries,
                active=False, execution_permitted=False)


def manifest(batch, sums):
    """Mac publisher. The result contains no free text from the candidate."""
    require(digest(canonical(batch))==BATCH and batch["execution_permitted"] is False
            and batch["input_approval"]["sha256"]==APPROVAL
            and batch["entries"].keys()==sums.keys(), "wrong batch or incomplete draft")
    entries={digest(canonical([role, item["registry_id"], item["approval_id"]])):sums[role]
             for role,item in batch["entries"].items()}
    return canonical(envelope(baseline(),entries))


def plain(path, *, directory=True):
    info=path.lstat()
    require(not getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and path.resolve(strict=True)==path and not path.is_symlink(), "redirected path")
    if directory:
        require(stat.S_ISDIR(info.st_mode), "not a directory")
    else:
        require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_size<=LIMIT,
                "not an exclusive small file")
    return info


def validate(raw, pin, spec):
    require(len(raw)<=LIMIT and digest(raw)==hash_value(pin), "receipt digest mismatch")
    doc=load(raw)
    require(isinstance(doc,dict) and isinstance(doc.get("entries"),dict)
            and canonical(envelope(spec,doc["entries"]))==raw, "unexpected receipt content")


def check_acl(doc):
    sid=doc["sid"]
    require(isinstance(sid,str) and re.fullmatch(r"S-1-5-21-(?:[0-9]+-){3}[0-9]+",sid),
            "unknown account SID")
    trusted={sid,"S-1-5-18","S-1-5-32-544"}
    require(doc["owner"] in trusted and isinstance(doc["rules"],list) and doc["rules"],
            "unverified owner or empty ACL")
    for ace in doc["rules"]:
        require(type(ace["mask"]) is int and ace["kind"] in ("Allow","Deny"), "unknown ACE")
        # Generic write/all, ACL/owner/delete, delete child, write attributes/data/EA.
        if ace["kind"]=="Allow" and ace["mask"] & 0x500D0156:
            # S-1-3-4 (OWNER RIGHTS) represents this object's current owner.
            # Validate the actual owner above, including for every new child.
            principal=doc["owner"] if ace["sid"]=="S-1-3-4" else ace["sid"]
            require(principal in trusted,"unexpected writer")


def host_acl(path):
    shell=Path("C:/Windows/System32/WindowsPowerShell/v1.0")
    script=r"""
$ErrorActionPreference='Stop'
$id=[Security.Principal.WindowsIdentity]::GetCurrent()
if($id.Name -ine "$([Environment]::MachineName)\admin"){ throw 'wrong account' }
$a=Get-Acl -LiteralPath $env:INTAKE_ACL_TARGET
$s=[Security.Principal.SecurityIdentifier]
$rules=@(foreach($r in $a.GetAccessRules($true,$true,$s)){
    @{sid=$r.IdentityReference.Value;kind=$r.AccessControlType.ToString();mask=[int]$r.FileSystemRights}
})
@{sid=$id.User.Value;owner=$a.GetOwner($s).Value;rules=$rules}|ConvertTo-Json -Depth 4 -Compress
"""
    env=dict(os.environ,INTAKE_ACL_TARGET=str(path),PSModulePath=str(shell/"Modules"))
    result=subprocess.check_output([str(shell/"powershell.exe"),"-NonInteractive","-NoProfile",
                                    "-Command",script],env=env,stdin=subprocess.DEVNULL,timeout=20)
    check_acl(load(result))


def intake(root, pin, raw=None, *, revision=REVISION):
    """An existing or partial slot is always read-only. Reconcile via verify."""
    spec=baseline()
    require(hash_value(pin)==hash_value(RECEIPT_SHA256) and revision==REVISION, "untrusted revision")
    plain(root)
    host_acl(root)
    inbox=root/("first-inbox-"+spec["issue_id"]+"-"+spec["version"])
    folder=inbox/revision
    receipt=folder/"manifest.json"
    if raw is not None:
        validate(raw,pin,spec)
        require(datetime.now(timezone.utc)<datetime.fromisoformat(spec["valid_until"]), "expired")
        inbox.mkdir(mode=0o700,exist_ok=True)
        plain(inbox)
        host_acl(inbox)
        folder.mkdir(mode=0o700)
        plain(folder)
        host_acl(folder)
        with receipt.open("xb") as out:
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
    plain(inbox)
    host_acl(inbox)
    plain(folder)
    host_acl(folder)
    require(list(folder.iterdir())==[receipt], "unexpected contents")
    before=plain(receipt,directory=False)
    host_acl(receipt)
    with receipt.open("rb") as stream:
        require(os.path.samestat(before,os.fstat(stream.fileno())), "replaced receipt")
        validate(stream.read(LIMIT+1),pin,spec)
    require(os.path.samestat(before,plain(receipt,directory=False)), "changed identity")
    return dict(revision=revision,sha256=pin,roles=spec["roles"],turns=spec["count"],pilots=len(spec["pilot_turns"]),
                status="verified_digests_only",execution_permitted=False)


def main():
    mode, package_pin, revision, pin=sys.argv[1:]
    require(mode in ("receive","verify") and os.name=="nt" and sys.flags.isolated
            and sys.flags.no_site and sys.dont_write_bytecode
            and platform.node().upper()=="DESKTOP-URC4GN2"
            and not any(os.getenv(k) for k in ("MULTICA_AGENT_ID","MULTICA_TOKEN",
                       "MULTICA_TASK_ID","MULTICA_TASK_ENV_FILE")), "host maintenance only")
    import ctypes
    user=ctypes.create_unicode_buffer(257)
    size=ctypes.c_ulong(len(user))
    require(ctypes.windll.advapi32.GetUserNameW(user,ctypes.byref(size))
            and user.value.lower()=="admin", "wrong receiver")
    home=Path.home()
    require(home==Path("C:/Users/admin"), "unexpected profile")
    root=home/".multica/integrations"
    pkg=Path(__file__).parent
    require(pkg==root/("first-standby-"+hash_value(package_pin)[:16]), "unexpected package")
    for directory in (home,root.parent,root,pkg):
        plain(directory)
        host_acl(directory)
    package(pkg,package_pin)
    raw=sys.stdin.buffer.read(LIMIT+1) if mode=="receive" else None
    return intake(root,pin,raw,revision=revision)


if __name__=="__main__":
    print(canonical(main()).decode())
