"""Atomic, additive internal selection. No synthesis, credential or master output."""
import base64
import json
import os
from pathlib import Path
from queue import Queue
import runpy
import subprocess
import secrets
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from uuid import UUID

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from role_first import binding
from role_reader import ROOT, file, check, read_base, measure
from selection_plan import digest, encode, merge, parse, receipt, require, selected_audio, validate_wav, verify_repair


def load(path, expected):
    module = dict(__file__=str(path), __name__="internal_validation")
    exec(compile(file(path,expected),str(path),"exec"),module)
    return SimpleNamespace(**module)


def validate_media(folder, profile, index):
    """Use the original episode validator. Only voices from the attested index may
    fill missing legacy cast entries or replace the historical voice for one turn."""
    selection = profile["selection"]
    if "assembly" in selection:
        deployed = load(folder/selection["assembly"],selection["assembly_sha256"])
        old = load(folder/"tools/adopt_p003_r7.py",deployed.LEGACY_SHA)
        engine, media = old.engine,old.media
    else:
        engine = load(folder/"tools/continue_episode.py",profile["native_sha256"]).engine
        media = engine.media
    rows = engine.media_rows()
    bound = {p["source_slot"]["id"]:p for p in index["pieces"]}
    original = media.validate_slot
    def validate(slot, data):
        item = bound[slot["id"]]
        require(item["source_slot"] == slot and item["voice"], "foreign source slot")
        speaker = slot["speaker"]
        if speaker not in media.VOICES:
            media.VOICES[speaker] = item["voice"]
        text,voice = original(slot,data)
        if item.get("adoption") or speaker in approved_cast:
            voice = item["voice"]
        return text,voice
    approved_cast = {r["source_slot"]["speaker"] for r in index["pieces"]
                     if r["source_slot"]["speaker"] not in media.VOICES}
    media.validate_slot = validate
    try:
        report,_ = media.check_index(SimpleNamespace(read_bytes=lambda:encode(index)),rows)
    finally:
        media.validate_slot = original
        for speaker in approved_cast:
            media.VOICES.pop(speaker,None)
    missing = {f"T{p['turn']}_{p['start']:03}_{p['end']:03}" for p in report["missing"]}
    require(not report["errors"] and report["verified_pieces"] == len(index["pieces"])
            and missing == {p["source_slot"] for p in index["unresolved"]},
            f"media validation failed: {report['errors'][:2]} gaps={sorted(missing)}")
    return report["status"]


def prefix(profile):
    return "assembly-prep-"+profile["version"]+"-"


def summary(index):
    return dict(issue_id=index["issue_id"], freeze_sha256=index["freeze_sha256"],
                verified_pieces=len(index["pieces"]), missing=[g["source_slot"] for g in index["unresolved"]],
                index_sha256=digest(encode(index)), internal_only=True)


def current(folder, profile, baseline):
    index, batches = baseline, []
    start = len(baseline["pieces"])
    dirs = []
    for path in folder.glob(prefix(profile)+"*"):
        suffix = path.name.removeprefix(prefix(profile))
        if suffix.isdigit() and int(suffix)>start:
            dirs.append((int(suffix),path))
    for count,path in sorted(dirs):
        meta = parse(file(path/"role-selection.json"))
        require(meta["parent_sha256"] == digest(encode(index)) and meta["proof"]["issue_id"] == index["issue_id"]
                and count > len(index["pieces"]) and meta["proof"]["choice"]["scope"] == "internal_assembly_only",
                "assembly chain changed")
        signed = file(path/"receipt.json",meta["receipt_sha256"])
        proof = meta["proof"]
        require(parse(signed)["confirmation"] == proof["confirmation"] and
                meta["receipt_sha256"] == proof["receipt_sha256"], "stored receipt changed")
        signed_data = parse(signed)
        recorded_scope = signed_data.get("selection",signed_data)
        require(all(recorded_scope[k] == v for k,v in proof["choice"].items())
                and signed_data.get("agent",signed_data.get("owner_id")) == proof["owner_id"]
                and signed_data.get("formal_index",signed_data.get("base_index_sha256")) == meta["parent_sha256"],
                "signed receipt no longer describes this index")
        sealed = {r["slot"]:r for r in signed_data.get("items",signed_data.get("receipts",[]))}
        raw = file(path/"audio-index.json",meta["index_sha256"])
        actual = parse(raw)
        selected = proof["choice"]["selections"]
        added = {r["source_slot"]["id"]:r for r in actual["pieces"] if r["source_slot"]["id"] in selected}
        require(added.keys() == selected.keys() and len(actual["pieces"]) == count
                and encode(merge(index,added)) == raw, "stored selection differs")
        for key,item in added.items():
            require(item["path"] == str(path/"selected"/(key+".wav")) and item["sha256"] == selected[key]
                    and item["adoption"]["owner_comment"] == proof["owner_comment"]
                    and item["adoption"]["source_sha256"] == sealed[key]["source_sha256"]
                    and item["sha256"] == sealed[key]["sha256"] and item["frames"] == sealed[key]["frames"]
                    and item["adoption"]["voice"] == sealed[key]["voice"]
                    and item["voice"] == sealed[key]["voice"].split("/")[0], "unbound index entry")
            validate_wav(file(Path(item["path"]),selected[key]),item)
        batches.append(meta)
        index = actual
    if batches:
        validate_media(folder,profile,index)
    return index,batches


def prepare(config, issue, index, proof, document, package, stage):
    from role_cast import observe
    p = config["episodes"][issue]
    folder = ROOT/p["directory"]
    scope = proof["choice"]
    require(proof["issue_id"] == issue and proof["owner_id"] == config["owner"]
            and digest(document) == proof["receipt_sha256"], "proof drift")
    signature = parse(document)
    previous,count,records = receipt(config,issue,scope,signature,proof["confirmation"])
    require(digest(encode(index)) == previous and len(index["pieces"]) == count, "new base; reconcile owner receipt")
    waves,manifest = selected_audio(package,scope,reviewed="repair_review" in proof)
    native = check(folder/"tools/continue_episode.py",p["native_sha256"],"check")
    require(all(index[k] == native[k] for k in ("issue_id","source_sha256","episode","text_version","freeze_sha256"))
            and native["freeze_sha256"] == p["freeze_sha256"] and index["issue_id"] == issue
            and native["source_sha256"] == p["source_sha256"], "freeze drift")
    minimum = parse(file(ROOT/"audio-speed-runtime/pace-v1/project-policy.json"))["minimum_ratio_bps"]
    added = {}
    (stage/"selected").mkdir()
    for key,signed in records.items():
        b = binding(config,issue,key)
        original = observe(b)
        item = manifest[key]
        row = native["cast"][key[1:4]]
        source = row["source_slot"]
        voice = f"{b['preset']}/{b['seed']}"
        require(original["status"] == "complete" and original["wav_sha256"] == item["original_sha256"] == signed["source_sha256"]
                and (original["request_sha256"],original["terminal_sha256"],original["job_id"],original["run_id"],original["pid"])
                == (item["request_sha256"],item["terminal_sha256"],item["generation"],item["run_id"],item["pid"])
                and signed.get("run",item["run_id"]) == item["run_id"] and signed.get("pid",item["pid"]) == item["pid"]
                and item["scope_id"] == b["scope_id"] and item["grant_id"] == b["grant_id"], "original Job drift")
        require(row["character_id"] == b["character_id"] and source["id"] == key and source["speaker"] == item["role"]
                and source["sha256"] == b["text_sha256"] == digest(item["text"].encode())
                and signed.get("text",item["text"]) == item["text"]
                and signed.get("text_sha256",source["sha256"]) == source["sha256"]
                and signed["voice"] == item["voice"] == voice
                and signed["decision"] in ("internal_assembly_only","adopted_internal_only")
                and signed.get("wav",signed.get("path")) == "review/"+key+".wav", "wrong approval, text or voice")
        raw = waves[key]
        pcm = validate_wav(raw,signed)
        repair = original.get("disposition") == "quality_hold" or "repair_review" in signature
        if repair:
            verify_repair(p.get("reviewed_repair"), proof, key, original, package, pcm, signature)
        else:
            require(original.get("integrity") and original["integrity"]["status"] in ("verified","awaiting_evidence"),
                    "source technical defect; require separate repair review")
        dest = stage/"selected"/(key+".wav")
        with dest.open("xb") as stream:
            stream.write(raw)
        if repair:
            from audio_integrity import check_audio
            require(not check_audio(dest, expected_sha256=signed["sha256"])["audio"]["risks"],
                    "repair still has technical defects")
        measurement = measure(dest,signed["sha256"],b["units"],p["detector"],minimum)
        require(measurement["status"] == "meets_minimum" and measurement["actual_ratio_bps"] == item["review_bps"],
                "original approved pace changed")
        added[key] = dict(source_slot=source,voice=b["preset"],path=str(dest),sha256=signed["sha256"],
                          bytes=len(raw),frames=signed["frames"],seconds=signed["frames"]/24000,
                          sample_rate=24000,channels=1,bits=16,run_id=original["run_id"],
                          request_sha256=original["request_sha256"],api_action=original["job_id"],
                          character_id=b["character_id"],
                          adoption=dict(owner_comment=proof["owner_comment"],confirmation=proof["confirmation"],
                                        source_sha256=original["wav_sha256"],voice=voice,
                                        registration_id=b["registration_id"],scope=scope["scope"],
                                        receipt_sha256=proof["receipt_sha256"],scope_id=b["scope_id"]))
    combined = merge(index,added)
    validate_media(folder,p,combined)
    return combined,added


def read_line(limit):
    channel = Queue(1)
    def read():
        channel.put(sys.stdin.buffer.readline(limit))
    Thread(target=read,daemon=True).start()
    line = channel.get(timeout=90)
    require(line.endswith(b"\n"), "incomplete relay")
    return parse(line)


VERIFY = """
$ErrorActionPreference='Stop'
$d = [Console]::In.ReadToEnd() | ConvertFrom-Json
$cert = [Security.Cryptography.X509Certificates.X509Certificate2]::new([Convert]::FromBase64String($d.cert))
$key = [Security.Cryptography.X509Certificates.RSACertificateExtensions]::GetRSAPublicKey($cert)
if ($key.KeySize -ne 3072 -or -not $key.VerifyData(
 [Convert]::FromBase64String($d.message), [Convert]::FromBase64String($d.signature),
 [Security.Cryptography.HashAlgorithmName]::SHA256, [Security.Cryptography.RSASignaturePadding]::Pkcs1)) {exit 1}
[Console]::Write("verified")
"""


def verify_dispatch(signature, nonce, run, execution):
    require(isinstance(signature,str) and len(signature)==512 and
            len(base64.b64decode(signature,validate=True))==384, "invalid dispatch signature")
    message = ("guard.dispatch/v1\n"+nonce+"\n"+run+"\n"+execution).encode()
    request = dict(signature=signature, message=base64.b64encode(message).decode(),
                   cert=base64.b64encode((HERE/"dispatch.cer").read_bytes()).decode())
    result = subprocess.run([r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe",
                             "-NoProfile","-NonInteractive","-EncodedCommand",
                             base64.b64encode(VERIFY.encode("utf-16le")).decode("ascii")],
                            input=json.dumps(request).encode(),capture_output=True,timeout=30)
    require(result.returncode==0 and result.stdout==b"verified", "dispatch signature rejected")


def process(config,issue,mode):
    p = config["episodes"][issue]
    folder = ROOT/p["directory"]
    baseline = read_base(folder,p)
    index,batches = current(folder,p,baseline)
    if mode in ("assembly-plan","assembly-check"):
        status = validate_media(folder,p,index)
        if mode == "assembly-plan":
            return index
        return dict(summary(index),status=status,batches=[s["proof"]["owner_comment"] for s in batches])
    require(mode in ("adopt-preview","adopt-role") and os.environ.get("SSH_CONNECTION"), "unknown mode or host")
    payload = read_line(50_000_000)
    proof = payload["proof"]
    document = base64.b64decode(payload["document"],validate=True)
    package = base64.b64decode(payload["package"],validate=True)
    saved = dict(receipt=proof["owner_comment"],selections=proof["choice"]["selections"])
    for meta in batches:
        if meta["proof"]["owner_comment"] == proof["owner_comment"]:
            require(meta["proof"] == proof and digest(document) == meta["receipt_sha256"]
                    and digest(package) == proof["choice"]["review_package_sha256"], "conflicting receipt")
            return dict(summary(index),**saved,status="already_applied")
    live = mode == "adopt-role"
    with TemporaryDirectory(prefix=".role-stage-",dir=folder if live else ROOT/"audio-speed-runtime") as scratch:
        stage = Path(scratch).resolve()/"batch"
        stage.mkdir()
        combined,added = prepare(config,issue,index,proof,document,package,stage)
        dest = folder/(prefix(p)+str(len(combined["pieces"])))
        for key,row in added.items():
            row["path"] = str(dest/"selected"/(key+".wav"))
        if not live:
            return dict(summary(combined),**saved,status="preview")
        require(not dest.exists() and not any(x.name != Path(scratch).name for x in folder.glob(".role-stage-*")),
                "competing or interrupted import")
        challenge = dict(nonce=secrets.token_hex(32),proof_sha256=digest(encode(proof)))
        operation = runpy.run_path(str(HERE/"guard_writer.py"))["operation"]
        execution = operation("sample.adopt", dict(resource=issue, version=challenge["proof_sha256"],
                              operation_id=proof["owner_comment"], issue_id=issue,
                              receipt_sha256=proof["receipt_sha256"]), config["project_id"])
        require((HERE/"dispatch.cer").is_file(), "missing Guard verification key")
        print(json.dumps(challenge),flush=True)
        response = read_line(2048)
        run = response.pop("run_id")
        signature = response.pop("dispatch_signature",None)
        require(response == challenge and str(UUID(run)) == run,"invalid owner response")
        meta = dict(proof=proof,run_id=run,parent_sha256=digest(encode(index)),
                    receipt_sha256=digest(document),index_sha256=digest(encode(combined)))
        for name,body in [("role-selection.json",encode(meta)),("receipt.json",document),("audio-index.json",encode(combined))]:
            with (stage/name).open("xb") as stream:
                stream.write(body)
                stream.flush()
                os.fsync(stream.fileno())
        latest,_ = current(folder,p,read_base(folder,p))
        require(latest == index and not dest.exists(), "assembly changed under import")
        verify_dispatch(signature,challenge["nonce"],run,execution)
        stage.rename(dest)  # Same-volume Windows rename fails if the target already exists.
        actual,history = current(folder,p,baseline)
        require(actual == combined and history[-1] == meta, "publication uncertain; reconcile by receipt")
        return dict(summary(actual),**saved,status="applied",path=str(dest/"audio-index.json"))


if __name__ == "__main__":
    issue,mode = sys.argv[1:]
    print(json.dumps(process(parse(file(HERE/"role_scopes.json")),issue,mode),ensure_ascii=True),flush=True)
