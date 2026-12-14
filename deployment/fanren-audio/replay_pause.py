"""Read the original Multica WAVs. Preview on temporary copies only, no enqueue or ticket."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "production_cycle"))
import install

ROOT = install.ROOT
POLICY = install.PACE.parent/"workflows/pace/project-policy.json"
CASES = (
    ("CLOU-123", "01a26823-8638-79c5-883f-237b6b4d4b29","01a26823-8557-7dc8-83e5-20105ec0bd65",
     "fbfb4a7ad55e982a260243e1de7a3341774bc51542a9172ff78660cba20caf88", 39, "listening_required"),
    ("CLOU-122", "01a263dc-3f9a-7516-9f18-5a8a904761f7","01a263dc-3f25-79d3-bad2-a15b67099e28",
     "083bc8bf4d3e62fec4c0c5d36dfd7c1dd85bf02c7e4f1cc38e580c4ce2c51fb4", 20, "no_safe_repair"),
    ("CLOU-122", "01a25d36-ba19-71a3-a002-0c582e164877","01a25d36-b970-72cd-9134-c87692400851",
     "9f993b6cab8e73dbffd8a0a90324ac7aeb103621b01c7b9c9f03bf6d05a5563c", 23, "review_original"),
)


def pcm(path):
    with wave.open(str(path)) as w:
        assert w.getparams()[:3]==(1,2,24000)
        return w.readframes(w.getnframes())


def main():
    if not __debug__:
        raise ValueError("enable replay assertions")
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true")
    args=parser.parse_args()
    audit=install.deploy(ROOT,"audit" if args.staged else "verify")
    policy=json.loads((ROOT/"pilot.json").read_bytes())
    cli=["multica","--workspace-id",policy["workspace_id"]]
    def read(*args):
        return json.loads(subprocess.check_output([*cli,*args,"--output","json"],timeout=40))
    entry=ROOT/"production"/audit["candidate"]/"production_cycle/entry.py"
    cmd=[sys.executable,"-IB",str(entry),"audio"] if args.staged else [str(ROOT/"audio-cycle")]
    for issue, comment, attachment, expected, units, outcome in CASES:
        card=read("issue","get",issue)
        assert card["project_id"]==policy["project_id"] and card["workspace_id"]==policy["workspace_id"]
        rows=read("issue","comment","list",card["id"],"--thread",comment,"--full")
        row,=[r for r in rows if r["id"]==comment and r["revision"]==1 and not r.get("deleted_at")]
        meta,=[a for a in row["attachments"] if a["id"]==attachment and a["comment_id"]==comment]
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp).resolve()
            saved=json.loads(subprocess.check_output([*cli,"attachment","download",attachment,"-o",folder],
                                                      timeout=45,stderr=subprocess.PIPE))
            source,=folder.glob("*.wav")
            assert saved["id"]==attachment and source.stat().st_size==meta["size_bytes"]
            assert sha256(source.read_bytes()).hexdigest()==expected
            detector=(dict(kind="frame_rms",threshold_pcm16="184",window_ms=10) if issue=="CLOU-123"
                      else dict(kind="sample_peak",threshold_pcm16="327.68"))
            reference=dict(unit="pronounced_han_characters",reference_id="C001 v2",reference_units=47,
                reference_effective_frames=262800,reference_sample_rate_hz=24000,minimum_ratio_bps=8000,
                detector=detector)
            spec=folder/"ref.json"
            spec.write_text(json.dumps(reference))
            dest=folder/"review"
            report=json.loads(subprocess.check_output([*cmd,"repair-preview","--wav",source,"--units",str(units),
                        "--sha256",expected,"--standard",spec,"--policy",POLICY,"--output",dest],timeout=30))
            assert report["status"]==outcome and sha256(source.read_bytes()).hexdigest()==expected
            print(issue, attachment, outcome,report["source"]["actual_ratio_bps"])
            if outcome!="listening_required":
                assert not dest.exists()
                continue
            assert json.loads((dest/"pause-review.json").read_bytes())==report
            original=pcm(source)
            derived=pcm(dest/"pause-review.wav")
            end=0
            kept=bytearray()
            for cut in report["repair"]["cuts"]:
                i,j=cut["start_frame"],cut["end_frame_exclusive"]
                assert end<=i<j
                kept.extend(original[2*end:2*i])
                assert original[2*i-2:2*i]==original[2*j:2*j+2]==bytes(2)
                assert max(abs(int.from_bytes(original[k:k+2],"little",signed=True)) for k in range(2*i,2*j,2))<=3
                end=j
            kept.extend(original[end*2:])
            assert kept==derived and len(report["repair"]["cuts"])==7
            assert 9500<=report["candidate"]["actual_ratio_bps"]<=10500
            print(report["candidate"]["effective_frames"], report["candidate"]["actual_ratio_bps"],
                  report["repair"]["candidate_sha256"], "kept PCM identical")


if __name__=="__main__":
    main()
