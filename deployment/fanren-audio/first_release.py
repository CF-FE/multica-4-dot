"""Build a pinned candidate in a NEW private folder only. No active release changes."""
import argparse
import os
import subprocess
from pathlib import Path
from datetime import datetime
import sys

if __name__ == "__main__":
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from first_episode import canonical, compile_profile, digest, load, require, uuid

HERE=Path(__file__).resolve().parent
RECORDING_CLIENT="3be2f0e142284e3daab9c4fa37c7bebd545eecd4443713d9aba3f1dc6bdd6403"


def recording_client():
    """Use the audited bytes bundled with this maintenance release or its source checkout."""
    from first_episode import asset
    root=HERE
    if HERE.name=="fanren-audio" and HERE.parent.name=="deployment":
        root=HERE.parents[1]/"authorization"
    return asset(root,dict(file="guard_writer.py",sha256=RECORDING_CLIENT))


SHARED=("role_cast.py","role_source.py","role_window.py","managed_voice.py","audio_pace.py",
        "audio_pace_policy.py","audio_integrity.py","guard_writer.py","cert.pem","endpoint.json","dispatch.cer")
EXTRA=("first_episode.py","first_cast.py","first_quota.py","first_reference.py","first_identity.py","first_registry.py",
       "voice_catalog.py","voice_sources.py","voice_inputs.py","first_direction.py","first_division.py",
       "first_join.py","first_reconcile.py","first_pair.py","first_handoff.py","first_workspace.py",
       "first_window.py","first_bridge.py","first_supervision.py","first_provider.py","first-179.sources.json")


def baseline():
    # The administrative build target is fixed independently of the candidate.
    raw = (HERE/"first-179.json").read_bytes()
    require(digest(raw)=="c35414bc88839d73cc1ef5a5ebbfd24d1c054273dd251d9995bb8fdee3eea9a9",
            "project input baseline changed")
    return load(raw)


def check_baseline(spec):
    base = baseline()
    if "resource_mandate" in base:
        require(spec.get("resource_mandate")==base["resource_mandate"], "resource mandate changed")
    for key in ("catalog_writer", "catalog_mandate", "voice_register", "required_base",
                "freeze_issue", "freeze_parent", "freeze_execution"):
        if key in base:
            require(spec.get(key) == base[key], "registered source changed: "+key)
    for key in ("schema","workspace_id","project_id","issue_id","episode","version","directory",
                "source","spoken","tsv","mapping","text_grant","text_attachment","reference_index",
                "pilot_turns","roles","count"):
        require(canonical(spec.get(key)) == canonical(base[key]), "foreign release input: "+key)
    if spec["enabled"] and "roles_binding" in base:
        for key, pinned in base["roles_binding"].items():
            require(uuid(spec[key]) == uuid(pinned), "unappointed first-take role")
        require(datetime.fromisoformat(spec["valid_until"]) <= datetime.fromisoformat(base["valid_until"]),
                "unreviewed expiry")
        if "input_approval" in spec:
            require(datetime.fromisoformat(spec["input_approval"]["valid_until"]) <=
                    datetime.fromisoformat(base["valid_until"]), "input approval exceeds mandate")
        import voice_sources
        voice_sources.policy(spec, base["issue_id"])

    # The same pinned project index caps expiry and every quota in compile_profile.


def assemble(path, expected, inputs, sources, read):
    raw = path.read_bytes()
    require(digest(raw)==expected,"different release input")
    spec = load(raw)
    check_baseline(spec)
    if "segments" in spec or "custody" in spec:
        import first_supply
        require(os.name=="posix" and not any(os.environ.get(k) for k in
                ("MULTICA_AGENT_ID","MULTICA_TASK_ID","MULTICA_TASK_ENV_FILE","MULTICA_TOKEN"))
                and read("user","profile","get")["id"]==spec["catalog_writer"],"private publisher only")
        first_supply.verify_publisher(spec,inputs,read)
    else:
        _,_,roles=compile_profile(spec,inputs)
        for speaker in baseline().get("required_base", []):
            require("base" in roles[speaker], "fixed-reference roles required")
    if spec.get("base_approvals"):
        from first_registry import binding
        binding(spec, inputs)
    uid=uuid(spec["issue_id"])
    require(len({uuid(spec[k]) for k in ("lead","reviewer","writer")})==3,"missing reviewer")
    from first_cast import attest, current_project
    posted = attest(spec,read)
    current_project(spec, read)
    from voice_catalog import check_release
    check_release(spec, inputs, read)
    if "voice_register" in baseline():
        import first_guard
        first_guard.confirm(spec, posted)
    files={key:sources[key] for key in SHARED}
    if spec.get("segments"):
        files["guard_writer.py"]=recording_client()
        for key in ("role_cast.py","role_window.py","managed_voice.py"):
            require(files[key]==(HERE/key).read_bytes(),"different segment runtime")
    files.update({name:(HERE/name).read_bytes() for name in EXTRA})
    if "voice_register" in spec:
        files["project-policy.json"]=(HERE/"project-policy.json").read_bytes()
    key = b"ENROLLED = {}"
    require(files["first_cast.py"].count(key)==1,"unreviewed adapter")
    files["first_cast.py"]=files["first_cast.py"].replace(key,b"ENROLLED = "+canonical({uid:expected}))
    files["first-active.json"]=raw
    files["SHA256.json"]=canonical({name:digest(blob) for name,blob in files.items()})
    return files


def verify(dst, expected):
    """Read back the transferred package against the publisher's manifest pin."""
    from first_episode import asset
    require(dst.is_absolute() and dst.resolve(strict=True)==dst, "redirected release directory")
    raw=asset(dst,dict(file="SHA256.json",sha256=expected))
    manifest=load(raw)
    names=set(SHARED+EXTRA+("first-active.json",))
    if "voice_register" in load(asset(dst,dict(file="first-active.json",sha256=manifest["first-active.json"]))):
        names.add("project-policy.json")
    require(set(manifest)==names and {p.name for p in dst.iterdir()}==names|{"SHA256.json"},
            "unexpected release inventory")
    for name in names:
        asset(dst,dict(file=name,sha256=manifest[name]))
    return expected


def build(path, expected, inputs, dst, sources, read):
    require(os.name=="posix", "build on the private publishing host, verify on Windows")
    files=assemble(path,expected,inputs,sources,read)
    require(dst.resolve()==dst and not dst.exists(),"use a new physical directory")
    dst.mkdir(mode=0o700)
    require(dst.stat().st_mode & 0o777 == 0o700, "private release directory required")
    for name,blob in files.items():
        with (dst/name).open("xb") as stream:
            stream.write(blob)
    return verify(dst,digest(files["SHA256.json"]))


if __name__=="__main__":
    if sys.argv[1:2]==["verify"]:
        _,_,folder,expected=sys.argv
        print(verify(Path(folder).absolute(),expected))
        sys.exit()
    import role_package
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path",type=Path)
    parser.add_argument("expected")
    parser.add_argument("inputs",type=Path)
    parser.add_argument("destination",type=Path)
    args=parser.parse_args()
    workspace=uuid(load(args.path.read_bytes())["workspace_id"])
    def read(*cmd):
        return load(subprocess.check_output(["multica","--workspace-id",workspace,*cmd,"--output","json"],timeout=30))
    print(build(args.path,args.expected,args.inputs.absolute(),args.destination.absolute(),role_package.sources(),read))
