// Jumping the song back or forward while practising (pure: no DOM).
import { noteEnd } from "./score.js";
export const JUMP_SECONDS = 5;
/** Where a jump of `delta` seconds from `from` lands, inside the song (`duration` is NaN until the audio knows it). */
export function jumpTarget(from, delta, duration) {
    return Math.max(0, Math.min(from + delta, Number.isFinite(duration) ? duration : Infinity));
}
/** The notes still to be sung at song time `t`: what is sung again after a jump back there, so its score starts over. */
export function notesAfter(notes, t) {
    return notes.flatMap((n, i) => (noteEnd(n) > t ? [i] : []));
}
