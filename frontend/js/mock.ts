// Dev/mock data: a short invented tune with timed lyrics and a synthesised backing track.

import type { Note } from "./types.js";
import type { RawSong } from "./api.js";

const WORDS = "Walk with me a long the qui et shore while the lamps a bove us burn so low and the night falls slow ly in soft and gold".split(" ");
const PITCHES = [62, 62, 64, 66, 67, 66, 64, 62, 59, 59, 62, 64, 66, 64, 62, 59, 57, 57, 59, 62, 64, 62, 59, 57, 55, 57, 59, 62];

export function mockRaw(): RawSong {
  const beat = 0.5;
  const melody_notes = PITCHES.map((pitch, i) => ({ pitch, start: 1 + i * beat, duration: beat * 0.9 }));
  // lyrics follow the notes one-to-one (word-level timestamps, as the real API provides)
  const lyrics = WORDS.slice(0, PITCHES.length).map((text, i) => ({ text, start: 1 + i * beat, duration: beat }));
  return { song_id: "mock", title: "Mock song (dev data)", artist: null, melody_notes, lyrics, vocal_audio_url: null };
}

const midiHz = (p: number): number => 440 * 2 ** ((p - 69) / 12);

/** Render a soft sine backing (the melody an octave down + a drone) to a WAV Blob URL. */
export function synthWavBlobUrl(notes: readonly Note[], { rate = 8000, tail = 2 }: { rate?: number; tail?: number } = {}): string {
  const end = notes.reduce((m, n) => Math.max(m, n.start + n.duration), 0) + tail;
  const n = Math.ceil(end * rate);
  const pcm = new Int16Array(n);
  for (const note of notes) {
    const f = midiHz(note.pitch - 12);
    const i0 = Math.floor(note.start * rate);
    const len = Math.floor(note.duration * rate);
    for (let i = 0; i < len && i0 + i < n; i++) {
      const env = Math.min(1, i / 200, (len - i) / 200);
      pcm[i0 + i] = (pcm[i0 + i] ?? 0) + Math.sin((2 * Math.PI * f * i) / rate) * 6000 * env;
    }
  }
  const buf = new ArrayBuffer(44 + n * 2);
  const v = new DataView(buf);
  const w = (o: number, s: string): void => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + n * 2, true); w(8, "WAVE"); w(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, rate, true); v.setUint32(28, rate * 2, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
  w(36, "data"); v.setUint32(40, n * 2, true);
  new Int16Array(buf, 44).set(pcm);
  return URL.createObjectURL(new Blob([buf], { type: "audio/wav" }));
}

/**
 * A pretend singer for ?mock=1&fakemic=1 (and frontend/e2e/specs/player-mock.spec.mjs): reports the melody's pitch, slightly sharp
 * and wobbling, with a rest every fifth note, so the scorer has something to chew on without a microphone.
 */
export function createFakeSinger(
  notes: readonly Note[],
  getTime: () => number,
  onFrame: (frame: { midi: number | null; rms: number }) => void,
  { intervalMs = 25 }: { intervalMs?: number } = {},
): { stop(): void } {
  const id = setInterval(() => {
    const t = getTime();
    const i = notes.findIndex((n) => n.start <= t && t < n.start + n.duration);
    const note = notes[i];
    const sings = note !== undefined && i % 5 !== 4;
    onFrame({ midi: sings ? note.pitch + 0.2 + 0.15 * Math.sin(t * 30) : null, rms: sings ? 0.2 : 0 });
  }, intervalMs);
  return { stop: () => clearInterval(id) };
}
