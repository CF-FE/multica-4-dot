"use strict";
// Reconstruct only deterministic measurements from the original WAV and execution.
// No model, receipt generation, network, edits to source assets or inferred listening conclusions.
const fs = require("node:fs");
const { createHash } = require("node:crypto");
const check = (ok, message) => { if (!ok) throw new Error(message); };

function measure(wav, execution) {
  const sha256 = createHash("sha256").update(wav).digest("hex");
  const standard = execution.audio_scope?.speed_standard;
  const slot = standard?.slots?.[0];
  check(execution.kind === "execution" && execution.registration_id && execution.registration_revision > 0 &&
    standard?.method === "rms-dbfs-minus40-10ms-trim-outer-silence" &&
    standard.measurement_unit === "pronounced_han_characters/second" &&
    standard.slots?.length === 1 && slot.slot_id && execution.speed_slots?.length === 1 &&
    execution.speed_slots[0].slot_id === slot.slot_id &&
    execution.speed_slots[0].sha256 === sha256 && execution.speed_artifact_sha256 === sha256 &&
    execution.evidence_refs.includes("sha256:" + sha256), "verify original single-slot execution and WAV");
  const count = slot.pronounced_han_characters;
  check(standard.reference_id && [count, standard.reference_characters, standard.reference_sample_rate_hz,
    standard.reference_effective_frames, standard.minimum_ratio_bps].every(n => Number.isSafeInteger(n) && n > 0),
    "missing frozen reference");
  const tag = i => wav.toString("ascii", i, i + 4);
  check(tag(0) === "RIFF" && tag(8) === "WAVE" && wav.readUInt32LE(4) + 8 === wav.length, "invalid RIFF");
  let fmt, data;
  for (let i = 12; i < wav.length;) {
    const n = wav.readUInt32LE(i+4), start = i+8;
    check(start+n+(n%2) <= wav.length, "truncated chunk");
    if (tag(i) === "fmt ") {
      check(!fmt && n >= 16, "ambiguous format");
      fmt = wav.subarray(start,start+n);
    }
    if (tag(i) === "data") {
      check(!data && n && n%2 === 0, "invalid data");
      data = wav.subarray(start,start+n);
    }
    i = start+n+(n%2);
  }
  check(fmt && data && fmt.readUInt16LE(0) === 1 && fmt.readUInt16LE(2) === 1 &&
    fmt.readUInt32LE(4) === 24000 && fmt.readUInt32LE(8) === 48000 &&
    fmt.readUInt16LE(12) === 2 && fmt.readUInt16LE(14) === 16, "expected 24kHz mono PCM16");
  let first = -1, last = 0;
  for (let frame = 0; frame < data.length/2; frame += 240) {
    const end = Math.min(frame+240, data.length/2);
    let sum = 0;
    for (let j = frame; j < end; j++) sum += data.readInt16LE(2*j)**2;
    if (sum*10000 >= (end-frame)*32768**2) {
      if (first < 0) first = frame;
      last = end;
    }
  }
  check(first >= 0, "no active frames");
  const frames = last-first;
  const ratio = BigInt(count)*24000n*BigInt(standard.reference_effective_frames)*10000n /
    (BigInt(frames)*BigInt(standard.reference_characters)*BigInt(standard.reference_sample_rate_hz));
  const timing = { pronounced_han_characters: count, effective_frames: frames, sample_rate_hz: 24000,
    actual_ratio_bps: Number(ratio) };
  const {slots, ...reference} = standard;
  return { ...reference, artifact_sha256: sha256, ...timing, segments: [{ slot_id:slot.slot_id, sha256, ...timing }] };
}
function run(wav, json, output) {
  const bytes = fs.readFileSync(json);
  const encoding = bytes[0] === 255 && bytes[1] === 254 ? "utf16le" : "utf8";
  const source = JSON.parse(bytes.toString(encoding).replace(/^\uFEFF/,""));
  const result = JSON.stringify(measure(fs.readFileSync(wav),source));
  // Windows PowerShell 5 redirects stdout as UTF-16. Native JSON consumers need UTF-8.
  if (output) fs.writeFileSync(output, result + "\n", {encoding:"utf8",flag:"wx",mode:0o600});
  return result;
}
module.exports = {measure,run};
if (require.main === module) console.log(run(...process.argv.slice(2)));
