"""11-08 v2: use the verified role index for the native media commands only."""
from hashlib import sha256
import json
from pathlib import Path
import runpy
import sys

ISSUE = "01a22d2f-8b1c-7d59-84fa-c09b81e2f8f5"
INDEX = "ee460973e6d7b3f35c46f2a580f55140afd67b1d9141c9fc207ba8a2f3d8e7ef"
RELEASE = "206a0289ceeab8c4d3783de357b507a8d5959b8f777d925c5cb1a2cc7ec48f11"
FILES = ("role_reader.py", "role_scopes.json", "audio_pace.py", "role_first.py", "role_cast.py",
         "win_role.py", "selection_plan.py", "win_assembly.py", "audio_integrity.py", "audio_pace_policy.py")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def use_selection(engine, index, digest):
    require(index["issue_id"] == ISSUE and digest == INDEX and not index["unresolved"]
            and len(index["pieces"]) == 53, "wrong, incomplete or superseded assembly")
    # media_rows rebuilds VOICES from BASE_VOICES and native selections on every read.
    voices = dict(engine.BASE_VOICES)
    for piece in index["pieces"]:
        speaker = piece["source_slot"]["speaker"]
        require(voices.setdefault(speaker, piece["voice"]) == piece["voice"], "cast conflict")
    engine.BASE_VOICES = voices
    # Keep the native validate_slot, full coverage, frame and WAV verification.


def main(args):
    require(args and args[0] in ("check", "assemble", "transcribe", "package", "recover"), "media only")
    folder = Path("D:/fanren-workspace/clou123-1108")
    lib = folder.parent/"audio-speed-runtime/role-readers"/RELEASE
    hashes = {name: sha256((lib/name).read_bytes()).hexdigest() for name in FILES}
    require(sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest() == RELEASE, "reader changed")
    sys.path.insert(0, str(lib))
    import role_reader
    from selection_plan import digest, encode, parse
    profile = parse(role_reader.file(lib/"role_scopes.json"))["episodes"][ISSUE]
    require(Path.cwd().resolve() == folder and profile["directory"] == folder.name, "wrong episode")
    entry = folder/"tools/continue_episode.py"
    role_reader.file(entry, profile["native_sha256"])
    index = role_reader.read_index(folder, profile)
    packager = runpy.run_path(str(entry))["packager"]
    engine = packager.episode
    use_selection(engine, index, digest(encode(index)))
    source = folder/"assembly-prep-v2-53/audio-index.json"
    role_reader.file(source, INDEX)
    report, _ = engine.media.check_index(source, engine.media_rows())
    require(report["status"] == "ready" and report["verified_pieces"] == 53,
            f"media preflight failed: {report['errors'][:2]}")
    if args == ["check"]:
        print(json.dumps(report))
        return 0
    if args[0] == "assemble":
        require(args == ["assemble", "--out", "assembly-v2"], "wrong assembly")
        out = folder/"assembly-v2"
        if not out.exists():
            engine.build_audio(index, out)
        role_reader.file(out/"audio-index.json", INDEX)
        _, mapping, _ = engine.open_assembly(out)
        print(json.dumps(dict(report, frames=mapping["frames"], master=mapping["master_sha256"])))
        return 0
    if args[0] in ("transcribe", "package", "recover"):
        role_reader.file(folder/"assembly-v2/audio-index.json", INDEX)
        if args[0] == "recover":
            require(args == ["recover", "--delivery", "delivery-v2"], "wrong delivery")
        else:
            require(args.count("--assembly") == 1 and args[args.index("--assembly")+1] == "assembly-v2",
                    "use selected master")
    return packager.main(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
