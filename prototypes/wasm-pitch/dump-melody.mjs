// Writes the synthetic melody and its per-sample pitch as raw float32 files, for the Python SwiftF0 experiment.
import { writeFileSync } from "node:fs";
import { makeMelody } from "./melody.mjs";

const dir = process.argv[2] ?? ".";
const m = makeMelody({ seed: 1, seconds: 30 });
writeFileSync(`${dir}/melody48.f32`, Buffer.from(m.signal.buffer));
writeFileSync(`${dir}/f0_48.f32`, Buffer.from(m.f0.buffer));
