"""Data-only replay of sealed assemblies. Never import a legacy episode script."""
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import stat
import sys
import wave

ISSUE = "01a22d2f-8b1c-7d59-84fa-c09b81e2f8f5"
BASE45 = "03e0a6d3ce44c78d9d505f2f0782a132d5c0580239bc9f659cdd2fb92c14dbc0"
BASE50 = "d305517d55e6112f9931289d239240f3f3f8b2714b7277cbff4d45c3c8e6d73c"
INDEX = "ee460973e6d7b3f35c46f2a580f55140afd67b1d9141c9fc207ba8a2f3d8e7ef"
SEALED = {
    "assembly-prep-v1-50": "9aad60939ad939b98b29548b31ab60aaff06612598683c3e5e6250287e27ebce",
    "assembly-prep-v1-51": "01dda702e7eb06753ce6686f51bdfbb00a0b280b4cec145402033b757e703ba7",
    "assembly-prep-v2-52": "4c52b86c7717892162620fa18345598f21591ae1e5b23be14f799a6a8ba94542",
    "assembly-prep-v2-53": "3974c05a061e9d922644affe2a9ff2d98bcffd39bc137a005b39c40be8378d61",
}


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return sha256(data).hexdigest()


def base122(folder, profile, file):
    """Reverse exactly the first additive selection. Do not guess a missing snapshot."""
    require(profile["episode"] == "11-07" and profile["version"] == "v1", "wrong baseline")
    index = json.loads(file(folder/"assembly-prep-v1-50/audio-index.json", BASE50))
    added = {"T013_000_039", "T015_000_071", "T017_000_048", "T024_000_032", "T037_000_017"}
    index["pieces"] = [p for p in index["pieces"] if p["source_slot"]["id"] not in added]
    index["unresolved"].extend(dict(turn=k[1:4], source_slot=k, reason="AWAITING_FIRST_ADOPTION") for k in added)
    index["unresolved"].sort(key=lambda item: item["turn"])
    require(digest((json.dumps(index, ensure_ascii=False, indent=2)+"\n").encode()) == BASE45,
            "changed historical 45-piece index")
    return index


def checked(folder, path, expected):
    require(path.is_absolute() and path.is_relative_to(folder) and path.resolve(strict=True) == path
            and not any(getattr(p.lstat(),"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        for p in (path,*path.parents)), "outside episode or redirected path")
    data = path.read_bytes()
    require(digest(data) == expected, "changed file "+path.name)
    return data


def validate_media(folder, profile, index, pending=None):
    """Check frozen text, each slot, gap, PCM shape and file digest, without model imports."""
    episode, version = profile["episode"], profile["version"]
    require(index["episode"] == episode and index["text_version"] == version and
            index["source_sha256"] == profile["source_sha256"] and
            index["reading_list_sha256"] == index["freeze_sha256"] == profile["freeze_sha256"], "wrong freeze")
    manifest = {("11-07","v1"): "turns-v1.json", ("11-08","v2"): "11-08-v2-production.json"}[episode, version]
    checked(folder, folder/"inputs"/manifest, index["freeze_sha256"])
    source = checked(folder,folder/"inputs"/f"{episode}-{version}.tsv",index["source_sha256"])
    rows = list(csv.reader(source.decode().splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE))[1:]
    bounds = {f"{n:03}":0 for n in range(1,len(rows)+1)}
    slots = []
    files = set()
    for piece in index["pieces"]:
        slot = piece["source_slot"]
        path = Path(piece["path"])
        root = folder
        require(path not in files and piece["voice"], "repeated file or missing voice")
        files.add(path)
        if pending and slot["id"] in pending[1]:
            root = pending[0]
            path = root/"selected"/(slot["id"]+".wav")
        data = checked(root,path,piece["sha256"])
        # Repaired legacy items retain the original recording size. The signed
        # final digest and exact frame count cover the selected bytes instead.
        final = piece.get("adoption",{}).get("final") or {}
        repaired = (final.get("sha256")==piece["sha256"] and final.get("frames")==piece["frames"]
                    and piece["path"].endswith("repaired.wav"))
        require((len(data)==piece["bytes"] or repaired) and (piece["channels"],piece["bits"],piece["sample_rate"])==(1,16,24000),
                "incorrect WAV envelope")
        with wave.open(io.BytesIO(data),"rb") as wav:
            require(wav.getparams()[:3]==(1,2,24000) and wav.getcomptype()=="NONE"
                    and wav.getnframes()==piece["frames"]>0 and len(wav.readframes(wav.getnframes()+1))==piece["frames"]*2,
                    "invalid PCM")
        slots.append((slot["id"],slot))
    slots.extend((gap["source_slot"],None) for gap in index["unresolved"])
    for key,slot in sorted(slots,key=lambda pair:pair[0]):
        turn,start,end = key[1:].split("_")
        start,end = int(start),int(end)
        row = rows[int(turn)-1]
        require(key==f"T{turn}_{start:03}_{end:03}" and row[0].removeprefix("P")==turn
                and bounds[turn]==start<end<=len(row[3]), "overlap or uncovered text")
        bounds[turn]=end
        if slot is not None:
            require(slot==dict(id=key,turn=turn,start=start,end=end,speaker=row[1],
                               sha256=digest(row[3][start:end].encode())), "shifted source slot")
    require(all(bounds[t]==len(rows[int(t)-1][3]) for t in bounds), "incomplete text")
    return "held" if index["unresolved"] else "ready"


def check_episode(folder):
    base = folder/"assembly-prep-v2-45"
    last = "c716b9761bcca50a8aa7304aa5a8d190ddda7adcafa56f9176510ffc4851c1b3"
    checked(folder,base/"audio-index.json",last)
    checked(folder,base/"p005-adoption.json","4899b78b3e839e691dbb4145f9111c29ded3a33db6ec6392cb2fba48e2c46d67")
    for count in (52,53):
        path = folder/f"assembly-prep-v2-{count}"
        meta = json.loads(checked(folder,path/"role-selection.json",SEALED[path.name]))
        checked(folder,path/"receipt.json",meta["receipt_sha256"])
        require(meta["parent_sha256"]==last, "changed chain")
        last = meta["index_sha256"]
        index = json.loads(checked(folder,path/"audio-index.json",last))
    require(last==INDEX and index["issue_id"]==ISSUE and len(index["pieces"])==53 and not index["unresolved"]
            and not any(anydir.is_dir() and anydir.name.split("-")[-1].isdigit()
                        and int(anydir.name.split("-")[-1])>53 for anydir in folder.glob("assembly-prep-v2-*")),
            "wrong or superseded assembly")
    require(validate_media(folder,dict(index,version="v2"),index)=="ready", "missing pieces")
    return dict(status="ready",verified_pieces=53,index_sha256=last,errors=[],missing=[])


if __name__=="__main__":
    require(sys.argv[1:]==["check"] and Path.cwd().resolve()==Path("D:/fanren-workspace/clou123-1108"),
            "read-only CLOU-123 check only")
    print(json.dumps(check_episode(Path.cwd().resolve())))
