// A harder synthetic test signal than steady tones: a sung-like melody with known pitch at every sample.
// Notes with portamento, vibrato, attack and release, a formant-like spectrum, breath noise, unvoiced
// consonant bursts and room noise. Pure (no I/O) so bench scripts and browser tests can share it.
export function makeRng(seed) {
  let s = seed >>> 0;
  const rand = () => ((s = (Math.imul(s, 1664525) + 1013904223) >>> 0) / 4294967296);
  const gauss = () => Math.sqrt(-2 * Math.log(rand() + 1e-12)) * Math.cos(2 * Math.PI * rand());
  return { rand, gauss };
}

/**
 * Returns { signal: Float32Array, f0: Float32Array (Hz per sample, 0 when unvoiced), env: Float32Array }.
 * `low`/`high` are MIDI note limits of the melody; roughly E2..A5 covers bass to soprano.
 */
export function makeMelody({ rate = 48000, seconds = 30, seed = 1, low = 40, high = 81, vibrato = true, breath = 0.12, room = 0.004 } = {}) {
  const { rand, gauss } = makeRng(seed);
  const n = Math.floor(rate * seconds);
  const signal = new Float32Array(n);
  const f0 = new Float32Array(n);
  const env = new Float32Array(n);
  let i = 0;
  let midi = low + Math.floor(rand() * (high - low));
  let phase = 0;
  const harmonics = 12;
  while (i < n) {
    // an unvoiced consonant (noise burst) or a pause before some notes
    const gap = rand() < 0.45 ? Math.floor(rate * (0.04 + rand() * 0.08)) : 0;
    for (let k = 0; k < gap && i < n; k++, i++) signal[i] = (rand() < 0.5 ? 0.12 : 0.02) * gauss();
    const nextMidi = Math.max(low, Math.min(high, Math.round(midi + (rand() - 0.5) * 14)));
    const dur = Math.floor(rate * (0.2 + rand() * 0.6));
    const glide = Math.floor(rate * 0.06);
    const vibDepth = vibrato && dur > rate * 0.4 ? 20 + rand() * 25 : 0; // cents
    const vibHz = 4.5 + rand() * 2;
    const from = midi;
    for (let k = 0; k < dur && i < n; k++, i++) {
      const t = k / rate;
      const slide = k < glide ? (1 - Math.cos((Math.PI * k) / glide)) / 2 : 1; // portamento from the last note
      let cents = (nextMidi - from) * 100 * slide - (nextMidi - from) * 100;
      if (vibDepth && t > 0.15) cents += vibDepth * Math.sin(2 * Math.PI * vibHz * (t - 0.15)) * Math.min(1, (t - 0.15) / 0.2);
      const hz = 440 * 2 ** ((nextMidi - 69 + cents / 100) / 12);
      phase += (2 * Math.PI * hz) / rate;
      const attack = Math.min(1, k / (rate * 0.03));
      const release = Math.min(1, (dur - k) / (rate * 0.05));
      const amp = Math.min(attack, release);
      let v = 0;
      for (let h = 1; h <= harmonics; h++) {
        const fh = h * hz;
        if (fh > rate / 2 - 500) break;
        const formant = 1 + 3 * Math.exp(-(((fh - 800) / 350) ** 2)) + 1.5 * Math.exp(-(((fh - 2400) / 500) ** 2));
        v += (formant / h) * Math.sin(h * phase);
      }
      signal[i] = amp * (0.22 * v + breath * 0.25 * gauss());
      f0[i] = amp > 0.3 ? hz : 0;
      env[i] = amp;
    }
    midi = nextMidi;
  }
  for (let k = 0; k < n; k++) signal[k] += room * gauss();
  let peak = 0;
  for (const v of signal) peak = Math.max(peak, Math.abs(v));
  const g = 0.8 / peak;
  for (let k = 0; k < n; k++) signal[k] *= g;
  return { signal, f0, env, rate };
}

/** Truth for an analysis window: the pitch at its centre, or 0 when unvoiced. */
export function truthAt(f0, centre) {
  return f0[Math.max(0, Math.min(f0.length - 1, centre))];
}
