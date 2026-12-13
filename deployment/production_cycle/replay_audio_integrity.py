"""Replay audio integrity against a read-only export of generated WAVs and receipts."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import unicodedata
import wave

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audio_integrity import check_audio


def _read(path):
    return json.loads(path.read_bytes())


def _original(root, name):
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root):
        raise ValueError(f"export path escapes root: {name}")
    return path


def _comparable(text):
    return "".join(char for char in text.casefold() if unicodedata.category(char)[0] in "LN")


def _asr(entry, evidence, frames):
    if evidence is None:
        return {"status": "absent"}
    if evidence["sha256"] != entry["sha"] or evidence["frames"] != frames:
        raise ValueError(f"ASR source binding differs for {entry['slot']}")
    expected = _comparable(entry["words"])
    recognized = _comparable(evidence["text"])
    return {
        "status": ("not_observed" if not recognized else
                   "text_matches" if recognized == expected else "difference_observed"),
        "suffix_matches": recognized.endswith(expected[-6:]) if recognized and expected else None,
        "engine": evidence["engine"],
    }


def _adoptions(root, receipt_names, final):
    adopted = {}
    for name in receipt_names:
        path = _original(root, name)
        card = path.parent.name
        receipt = _read(path)
        selection = receipt.get("selection", receipt)
        items = receipt["items"] if "items" in receipt else receipt["receipts"]
        limits = receipt.get("limitations", receipt.get("reserved"))
        if selection["scope"] != "internal_assembly_only" or not limits or not receipt.get("confirmation"):
            raise ValueError(f"invalid internal-use receipt: {name}")
        slots = [item["slot"] for item in items]
        if len(slots) != len(set(slots)) or set(slots) != set(selection["selections"]):
            raise ValueError(f"receipt slots differ from the selection: {name}")
        for item in items:
            key = card, item["slot"]
            row = final[key]
            claim = row["claim"]
            digest = item["sha256"]
            if (key in adopted or item["decision"] not in {"adopted_internal_only", "internal_assembly_only"}
                    or digest != selection["selections"][item["slot"]] or digest != row["review_sha256"]
                    or item["source_sha256"] != claim["wav_sha256"] or item["voice"] != row["voice"]):
                raise ValueError(f"adoption binding differs: {name} {key}")
            if "text" not in item and "text_sha256" not in item:
                raise ValueError(f"adoption has no frozen text reference: {name} {key}")
            if "text" in item and item["text"] != row["words"]:
                raise ValueError(f"adoption text differs: {name} {key}")
            if "text_sha256" in item and item["text_sha256"] != sha256(row["words"].encode()).hexdigest():
                raise ValueError(f"adoption text digest differs: {name} {key}")
            if "run" in item and (item["run"], item["pid"]) != (claim["run_id"], claim["pid"]):
                raise ValueError(f"adoption run differs: {name} {key}")
            wav = _original(root, row["review"])
            if sha256(wav.read_bytes()).hexdigest() != digest:
                raise ValueError(f"adopted WAV digest differs: {name} {key}")
            with wave.open(str(wav), "rb") as source:
                if source.getnframes() != item["frames"]:
                    raise ValueError(f"adopted WAV frames differ: {name} {key}")
            adopted[key] = {
                "scope": selection["scope"],
                "confirmation": receipt["confirmation"],
                "review_sha256": digest,
                "posted_to_assembly": item.get("posted_to_assembly"),
                "limitations": limits,
            }
    return adopted


def replay(root, *, samples_per_frame, codec_rate, adoption_receipts=()):
    root = Path(root).resolve(strict=True)
    generation_rows = _read(_original(root, "generation-audit.json"))
    generated = {}
    for entry in generation_rows:
        key = str(entry["card"]), entry["slot"]
        if key in generated:
            raise ValueError(f"duplicated generation evidence: {key}")
        generated[key] = entry
    if not generated:
        raise ValueError("generation evidence is empty")

    final = {}
    asr = {}
    for card in sorted({card for card, _ in generated}):
        for row in _read(_original(root, Path(card) / "final.json")):
            key = card, row["slot"]
            if key in final or str(row["card"]) != card:
                raise ValueError(f"invalid final evidence: {key}")
            final[key] = row
        asr[card] = _read(_original(root, Path(card) / "ASR.json"))
    if final.keys() != generated.keys():
        raise ValueError("final and generation records do not cover the same slots")
    adoptions = _adoptions(root, adoption_receipts, final)

    results = []
    for key, entry in generated.items():
        card, slot = key
        row = final[key]
        claim = row["claim"]
        job = claim["job"]
        native_terminal = job["pid"], job["actual_exit_code"], job["own_job_active_processes_after"]
        if (claim["slot_id"] != slot or claim["wav_sha256"] != entry["sha"] or
                claim["request_sha256"] != entry["request"] or claim["terminal_sha256"] != entry["terminal"] or
                claim["pid"] != entry["pid"] or row["words"] != entry["words"] or
                native_terminal != (entry["pid"], entry["exit"], entry["after"])):
            raise ValueError(f"source evidence does not agree: {key}")
        generation = {
            "max_new_tokens": entry["generation"]["max_new_tokens"],
            "samples_per_frame": samples_per_frame,
            "sample_rate_hz": codec_rate,
            "terminal_reason": entry.get("terminal_reason"),
            "generated_tokens": entry.get("generated_tokens"),
        }
        audit = check_audio(_original(root, row["original"]), expected_sha256=entry["sha"], generation=generation)
        metrics = audit["audio"]
        if (metrics["sha256"] != entry["sha"] or metrics.get("frames") != entry["frames"] or
                metrics.get("sample_rate_hz") != entry["rate"]):
            raise ValueError(f"WAV readback differs from source evidence: {key}")
        results.append({
            "card": card,
            "slot": slot,
            "job": claim["job_id"],
            "run": claim["run_id"],
            "native_exit_code": entry["exit"],
            "previous_disposition": row["disposition"],
            "asr": _asr(entry, asr[card].get(entry["sha"]), metrics["frames"]),
            "prior_internal_adoption": adoptions.get(key),
            **audit,
        })
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--samples-per-frame", required=True, type=int)
    parser.add_argument("--codec-rate", required=True, type=int)
    parser.add_argument("--adoption-receipt", action="append", default=[], type=Path)
    parser.add_argument("--expect", type=int, nargs=3, metavar=("WAVS", "TECHNICAL_HOLDS", "ADOPTIONS"))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    results = replay(args.root, samples_per_frame=args.samples_per_frame, codec_rate=args.codec_rate,
                     adoption_receipts=args.adoption_receipt)
    statuses = Counter(item["status"] for item in results)
    adopted = sum(item["prior_internal_adoption"] is not None for item in results)
    counts = [len(results), statuses["technical_hold"], adopted]
    if args.expect and counts != args.expect:
        parser.exit(1, f"WAV, technical-hold and adoption counts {counts} differ from {args.expect}\n")
    if args.json:
        print(json.dumps(results, ensure_ascii=True, indent=2))
        return
    for item in results:
        risks = item["audio"]["risks"] + item["generation"]["risks"]
        print(item["card"], item["slot"], item["audio"]["duration_seconds"], item["status"],
              item["generation"]["termination"], item["asr"]["status"], ",".join(risks) or "-",
              "internally_adopted" if item["prior_internal_adoption"] else "-")
    print(f"WAVs {counts[0]}, technical holds {counts[1]}, linked historical internal adoptions {counts[2]}")


if __name__ == "__main__":
    main()
