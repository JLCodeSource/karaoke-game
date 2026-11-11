// Latency calibration (pure). The singer taps, claps or says "ta" on a row of clicks; the offset between each
// click and the voice onset that follows it is the delay the scorer should allow for (input latency plus reaction).

/** Onsets (seconds) in a series of {t, rms} frames: where the level jumps above the recent floor. */
export function detectOnsets(frames, { ratio = 3, minRms = 0.03, refractory = 0.3, floorDecay = 0.9 } = {}) {
  const onsets = [];
  let floor = minRms / ratio;
  let last = -Infinity;
  for (const { t, rms } of frames) {
    if (rms >= minRms && rms > floor * ratio && t - last >= refractory) {
      onsets.push(t);
      last = t;
    }
    floor = rms < floor ? rms : floor * floorDecay + rms * (1 - floorDecay);
  }
  return onsets;
}

/** Median offset between each click and the first onset in [click - early, click + late]; null with too few matches. */
export function estimateLatency(clicks, onsets, { early = 0.1, late = 0.6, minMatches = 3 } = {}) {
  const offsets = [];
  for (const click of clicks) {
    const onset = onsets.find((o) => o >= click - early && o <= click + late);
    if (onset !== undefined) offsets.push(onset - click);
  }
  if (offsets.length < minMatches) return null;
  offsets.sort((a, b) => a - b);
  const mid = offsets.length >> 1;
  return offsets.length % 2 ? offsets[mid] : (offsets[mid - 1] + offsets[mid]) / 2;
}

const KEY = "karaoke.latency";

/** Remembered latency in seconds (0 when none, or when storage is unavailable). */
export function loadLatency(storage = globalThis.localStorage) {
  try {
    const v = Number.parseFloat(storage?.getItem(KEY));
    return Number.isFinite(v) ? v : 0;
  } catch {
    return 0;
  }
}

export function saveLatency(seconds, storage = globalThis.localStorage) {
  try {
    storage?.setItem(KEY, String(seconds));
  } catch {
    /* storage unavailable: the value only lasts for this page */
  }
}
