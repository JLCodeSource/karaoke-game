// The ghost line: your best attempt at a song, drawn faintly so you can sing against it. A recorder keeps the sung
// pitch (in the note's octave, as the trail shows it) for the whole song; when the song ends the attempt replaces the
// stored one if it scored higher. Kept in this browser, per song.

export const MAX_POINTS = 24000; // about 8 minutes at the microphone's frame rate
const MAX_GAP = 0.15; // seconds between points before the line breaks
const key = (songId) => `ghost:${songId}`;
const round = (value, step) => Math.round(value / step) * step;

export function createRecorder() {
  let points = [];
  return {
    /** Add the pitch at song time t (null: silent). Going back in time drops what came after. */
    add(t, midi) {
      if (points.length && t <= points[points.length - 1][0]) points = points.filter(([at]) => at < t);
      if (points.length >= MAX_POINTS) return;
      const time = Number(round(t, 0.01).toFixed(2));
      points.push([time, midi === null || midi === undefined ? null : Number(round(midi, 0.1).toFixed(1))]);
    },
    points: () => points.slice(),
    reset() {
      points = [];
    },
  };
}

export function loadGhost(songId, storage = globalThis.localStorage) {
  try {
    const value = JSON.parse(storage?.getItem(key(songId)) ?? "null");
    return value && Number.isFinite(value.score) && Array.isArray(value.points) ? value : null;
  } catch {
    return null;
  }
}

/** Keep this attempt if it beat the stored one. Returns { saved, best } (best: the score now stored, or null). */
export function saveIfBest(songId, points, score, storage = globalThis.localStorage) {
  const stored = loadGhost(songId, storage);
  if (!points.some(([, midi]) => midi !== null)) return { saved: false, best: stored?.score ?? null };
  if (stored && stored.score >= score) return { saved: false, best: stored.score };
  try {
    storage?.setItem(key(songId), JSON.stringify({ score, points }));
    return { saved: true, best: score };
  } catch {
    return { saved: false, best: stored?.score ?? null };
  }
}

/** The ghost's points between t0 and t1 as runs for the roll (see trail.js trailPath). */
export function ghostRuns(points, t0, t1) {
  const runs = [];
  let run = null;
  let last = null;
  for (const [t, midi] of points) {
    if (t < t0 - MAX_GAP || t > t1 + MAX_GAP) continue;
    if (midi === null) {
      run = null;
    } else if (run && last !== null && t - last <= MAX_GAP) {
      run.points.push({ t, midi });
    } else {
      run = { status: "ghost", points: [{ t, midi }] };
      runs.push(run);
    }
    last = midi === null ? null : t;
  }
  return runs;
}
