"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const {measure} = require("./review-wav.cjs");

function fixture(samples = [0, 500, 0, -500, 0]) {
  const size = 480*samples.length;
  const wav = Buffer.alloc(44+size);
  wav.write("RIFF"); wav.writeUInt32LE(36+size,4); wav.write("WAVEfmt ",8);
  wav.writeUInt32LE(16,16); wav.writeUInt16LE(1,20); wav.writeUInt16LE(1,22);
  wav.writeUInt32LE(24000,24); wav.writeUInt32LE(48000,28); wav.writeUInt16LE(2,32);
  wav.writeUInt16LE(16,34); wav.write("data",36); wav.writeUInt32LE(size,40);
  samples.forEach((n,i) => {for(let j=0;j<240;j++) wav.writeInt16LE(n,44+480*i+j*2);});
  const sha256 = createHash("sha256").update(wav).digest("hex");
  const speed_standard = {method:"rms-dbfs-minus40-10ms-trim-outer-silence",
    measurement_unit:"pronounced_han_characters/second", slots:[{slot_id:"s",pronounced_han_characters:1}],
    minimum_ratio_bps:8000,reference_id:"frozen",reference_characters:1,reference_sample_rate_hz:24000,
    reference_effective_frames:480};
  const receipt = {kind:"execution",registration_id:"r",registration_revision:6,
    audio_scope:{speed_standard},speed_artifact_sha256:sha256,evidence_refs:["sha256:"+sha256],
    speed_slots:[{slot_id:"s",sha256}]};
  return {wav,receipt};
}
test("outer silence only, exact floor, no independent judgement",()=>{
  const {wav,receipt}=fixture();
  const m=measure(wav,receipt);
  assert.equal(m.effective_frames,720);
  assert.equal(m.actual_ratio_bps,6666);
  assert.equal(m.segments[0].sha256,receipt.speed_artifact_sha256);
  assert.equal(m.outcome,undefined);
});
test("changed input, slot or method must stop",()=>{
  const {wav,receipt}=fixture();
  assert.throws(()=>measure(wav.subarray(1),receipt));
  assert.throws(()=>measure(wav,{...receipt,speed_slots:[]}));
  receipt.audio_scope.speed_standard.method="other";
  assert.throws(()=>measure(wav,receipt));
});
test("no measurable speech above threshold",()=>{
  const {wav,receipt}=fixture([0,327,-327]);
  assert.throws(()=>measure(wav,receipt),/no active frames/);
});
test("Windows input and output are interoperable and never overwrite originals", t => {
  const fs = require("node:fs");
  const path = require("node:path");
  const root = fs.mkdtempSync(path.join(require("node:os").tmpdir(),"dsh-measure-"));
  const {run} = require("./review-wav.cjs");
  const {wav,receipt}=fixture();
  const [audio,source,out] = ["clip.wav","input.json","output.json"].map(x=>path.join(root,x));
  t.after(()=>{for(const p of [audio,source,out]) if(fs.existsSync(p))fs.unlinkSync(p);fs.rmdirSync(root);});
  fs.writeFileSync(audio,wav);
  fs.writeFileSync(source,"\uFEFF"+JSON.stringify(receipt),"utf16le");
  const result=run(audio,source,out);
  assert.equal(fs.readFileSync(out,"utf8"), result+"\n");
  assert.throws(()=>run(audio,source,out),/EEXIST/);
  assert.throws(()=>run(audio,source,audio),/EEXIST/);
  assert.deepEqual(fs.readFileSync(audio),wav);
});
