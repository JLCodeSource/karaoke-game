// Correctness tests for the wasm detectors (run in CI by ./bench.sh test.mjs after ./build.sh).
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { detectPitch } from "../../frontend/js/pitch.js";
import { makeMelody } from "./melody.mjs";

const RATE = 48000;
async function load(file) {
  const { instance } = await WebAssembly.instantiate(await readFile(new URL(`./dist/${file}`, import.meta.url)), {});
  const x = instance.exports;
  return { x, frame: new Float32Array(x.memory.buffer, x.frame_ptr(), x.frame_capacity()) };
}
const variants = { scalar: await load("pitch_scalar.wasm"), simd: await load("pitch_simd.wasm") };
const yin = (m, s, sr = RATE) => { m.frame.set(s); const hz = m.x.detect_yin(s.length, sr, 70, 900, 0.15, 0.01); return hz > 0 ? hz : null; };
const mpm = (m, s, sr = RATE) => { m.frame.set(s); const hz = m.x.detect_mpm(s.length, sr, 70, 900, 0.9, 0.6, 0.01); return hz > 0 ? hz : null; };
const tone = (hz, size = 2048, harmonics = 4) => Float32Array.from({ length: size }, (_, i) => { let v = 0; for (let h = 1; h <= harmonics; h++) v += Math.sin((2 * Math.PI * hz * h * i) / RATE) / h; return 0.3 * v; });
const cents = (a, b) => Math.abs(1200 * Math.log2(a / b));

for (const [name, m] of Object.entries(variants)) {
  test(`${name}: yin matches the JS YIN on tones across the vocal range`, () => {
    for (const hz of [82.41, 130.81, 196, 261.63, 440, 659.25, 880]) {
      const want = detectPitch(tone(hz), RATE).hz, got = yin(m, tone(hz));
      assert.ok(got !== null, `no pitch at ${hz}`);
      assert.ok(cents(got, want) < 0.5, `${hz} Hz: js ${want}, wasm ${got}`);
    }
  });
  test(`${name}: mpm finds the pitch within 5 cents`, () => {
    for (const hz of [82.41, 130.81, 196, 261.63, 440, 659.25, 880]) {
      const got = mpm(m, tone(hz));
      assert.ok(got !== null && cents(got, hz) < 5, `${hz} Hz: wasm ${got}`);
    }
  });
  test(`${name}: yin agrees with the JS on a sung melody (same frames, same verdict)`, () => {
    const melody = makeMelody({ seed: 7, seconds: 6 });
    let compared = 0;
    for (let start = 0; start + 2048 <= melody.signal.length; start += 1024) {
      const frame = melody.signal.subarray(start, start + 2048);
      const js = detectPitch(frame, RATE)?.hz ?? null, w = yin(m, frame);
      assert.equal(js === null, w === null, `voiced verdict differs at sample ${start}`);
      if (js !== null) assert.ok(cents(js, w) < 1, `frame at ${start}: js ${js}, wasm ${w}`);
      compared++;
    }
    assert.ok(compared > 100);
  });
  test(`${name}: silence, quiet noise and loud noise give no pitch`, () => {
    assert.equal(yin(m, new Float32Array(2048)), null);
    assert.equal(mpm(m, new Float32Array(2048)), null);
    let seed = 3;
    const noise = (amp) => Float32Array.from({ length: 2048 }, () => ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5) * amp);
    assert.equal(yin(m, noise(0.002)), null);
    assert.equal(mpm(m, noise(0.002)), null);
    assert.equal(yin(m, noise(1.5)), null);
  });
  test(`${name}: works at a decimated rate and rejects bad arguments without crashing`, () => {
    const low = Float32Array.from({ length: 683 }, (_, i) => 0.4 * Math.sin((2 * Math.PI * 220 * i) / 16000));
    assert.ok(cents(yin(m, low, 16000), 220) < 2);
    assert.equal(m.x.detect_yin(0, RATE, 70, 900, 0.15, 0.01), 0);
    assert.equal(m.x.detect_yin(2048, 0, 70, 900, 0.15, 0.01), 0);
    assert.equal(m.x.detect_mpm(2048, RATE, 900, 70, 0.9, 0.6, 0.01), 0);
    assert.equal(m.x.detect_yin(100000, RATE, 70, 900, 0.15, 0.01) >= 0, true); // longer than the buffer is clamped
  });
}
test("scalar and simd builds agree", () => {
  for (const hz of [110, 220, 330]) assert.ok(cents(yin(variants.scalar, tone(hz)), yin(variants.simd, tone(hz))) < 0.1);
});
