// Key change (pure: no DOM, no audio). A shift of whole semitones moves the melody's note targets; the audio is
// shifted by the mixer's pitch shifter (mix.js). The chosen key is remembered per song in this browser.

const KEY = "songKeys";
export const MAX_SHIFT = 6;

export function clampShift(value) {
  const n = Math.round(Number(value));
  if (!Number.isFinite(n)) return 0;
  return Math.min(MAX_SHIFT, Math.max(-MAX_SHIFT, n)) || 0;
}

export const describeShift = (shift) => (shift === 0 ? "Original key" : shift > 0 ? `+${shift}` : `−${-shift}`);

/**
 * Move every note's pitch to its original plus `shift`, in place (the scorer and the roll keep their reference to
 * the same array). Returns the original pitches; pass them back in on later calls.
 */
export function applyShift(notes, shift, original = notes.map((n) => n.pitch)) {
  notes.forEach((n, i) => {
    n.pitch = original[i] + shift;
  });
  return original;
}

function readAll(storage) {
  try {
    const all = JSON.parse(storage?.getItem(KEY) ?? "{}");
    return all && typeof all === "object" && !Array.isArray(all) ? all : {};
  } catch {
    return {};
  }
}

export const loadKey = (songId, storage = globalThis.localStorage) => clampShift(readAll(storage)[songId] ?? 0);

export function saveKey(songId, shift, storage = globalThis.localStorage) {
  const all = readAll(storage);
  const value = clampShift(shift);
  if (value === 0) delete all[songId];
  else all[songId] = value;
  try {
    storage?.setItem(KEY, JSON.stringify(all));
  } catch {
    // storage unavailable: the key lasts for this page
  }
}
