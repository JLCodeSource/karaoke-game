// Synthesised audio for the browser tests: never a recording (AGENTS.md, "Test data").

/** A mono 16-bit PCM WAV of `sample(t)` (-1..1) for `seconds` at `rate` Hz. */
export function wavOf(sample, seconds, rate = 8000) {
  const n = Math.floor(seconds * rate), buf = Buffer.alloc(44 + n * 2);
  buf.write("RIFF", 0); buf.writeUInt32LE(36 + n * 2, 4); buf.write("WAVEfmt ", 8); buf.writeUInt32LE(16, 16); buf.writeUInt16LE(1, 20); buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(rate, 24); buf.writeUInt32LE(rate * 2, 28); buf.writeUInt16LE(2, 32); buf.writeUInt16LE(16, 34); buf.write("data", 36); buf.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) buf.writeInt16LE(Math.round(Math.max(-1, Math.min(1, sample(i / rate))) * 32767), 44 + i * 2);
  return buf;
}

/** A steady sine at `hz`, quiet enough to sit under a voice: the backing night.mjs serves. */
export const sineWav = (seconds = 6.5, hz = 220, rate = 8000) => wavOf((t) => Math.sin(2 * Math.PI * hz * t) * (3000 / 32767), seconds, rate);

const midiHz = (pitch) => 440 * 2 ** ((pitch - 69) / 12);

/**
 * A pretend singer: `notes` ({pitch (MIDI), start, duration} in seconds) as a voice-like tone (a fundamental and two
 * overtones), silence between them. Chrome loops this file as the fake microphone (--use-file-for-fake-audio-capture).
 */
export function sungWav(notes, seconds, rate = 16000) {
  return wavOf((t) => {
    const note = notes.find((n) => t >= n.start && t < n.start + n.duration);
    if (!note) return 0;
    const f = midiHz(note.pitch), w = 2 * Math.PI * f * t;
    const edge = Math.min(1, (t - note.start) / 0.02, (note.start + note.duration - t) / 0.02); // no clicks
    return edge * 0.4 * (Math.sin(w) + 0.4 * Math.sin(2 * w) + 0.2 * Math.sin(3 * w));
  }, seconds, rate);
}

/** The tune every seeded song uses and the fake microphone sings: eight notes from 1 s, 0.6 s apart. */
export const TUNE = [62, 64, 66, 67, 66, 64, 62, 59].map((pitch, i) => ({ pitch, start: 1 + i * 0.6, duration: 0.5 }));

/**
 * A song sung on one pitch: `count` notes from 1 s, 0.6 s apart. With a microphone that `held` that pitch, a singer who
 * starts at any moment is in tune on every note (the fake microphone loops its file from whenever it starts).
 */
export const ONE_PITCH = 62;
export const oneNote = (count = 8, pitch = ONE_PITCH) => Array.from({ length: count }, (_, i) => ({ pitch, start: 1 + i * 0.6, duration: 0.5 }));
/** A fake microphone that holds `pitch` (MIDI) for longer than it loops. */
export const held = (pitch = ONE_PITCH) => [{ pitch, start: 0, duration: 9 }];
