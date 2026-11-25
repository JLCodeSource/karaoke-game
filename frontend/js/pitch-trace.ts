// Pitch debug trace: while `?debug=pitch` is on, every pitch frame the player's detector reports is kept in a ring
// buffer; when the run stops it is uploaded to the server (karaoke_app/pitch_traces.py) and offered as a download.
// Pure apart from the injected fetch and clock, so the tests cover all of it.

export type TraceSource = "phone" | "laptop" | "fake";

export interface TraceFrame {
  t: number;
  source: TraceSource;
  detector: string;
  hz: number | null;
  clarity: number;
  rms: number;
  voiced: boolean;
  smoothedHz: number | null;
  shownMidi: number | null;
  targetMidi: number | null;
  songTime: number | null;
}

export type TraceRow = (string | number | boolean | null)[];

export interface PitchTrace {
  version: 1;
  started_at: string;
  fields: readonly string[];
  rows: TraceRow[];
}

export interface TraceBuffer {
  record(frame: TraceFrame): void;
  readonly size: number;
  snapshot(): PitchTrace;
  clear(): void;
}

export interface TraceOutcome {
  trace: PitchTrace;
  uploaded: boolean;
  traceId?: string;
  error?: string;
}

export interface TraceSession {
  record(frame: TraceFrame): void;
  finish(): Promise<TraceOutcome | null>;
}

export interface TraceSessionOptions {
  enabled: boolean;
  fetchImpl?: typeof fetch;
  now?: () => number;
  capacity?: number;
}

export interface ReplayPoint {
  t: number;
  hz: number | null;
  shownHz: number | null;
  midi: number | null;
}

export interface Replay {
  points: ReplayPoint[];
  jumps: number;
  dropouts: number;
}

export const FIELDS: readonly string[] = ["t", "source", "detector", "hz", "clarity", "rms", "voiced", "smoothed_hz", "shown_midi", "target_midi", "song_time"];
export const TRACE_URL = "/api/v1/debug/pitch-traces";
const DEFAULT_CAPACITY = 12000; // two minutes at 100 frames a second: about 1 MB of JSON, under the server's 2 MB cap
const JUMP_SEMITONES = 6;

/** `?debug=pitch` switches tracing on (plain `?debug` only shows the live readout). */
export function traceRequested(search: string): boolean {
  return new URLSearchParams(search).get("debug") === "pitch";
}

const rowOf = (f: TraceFrame): TraceRow => [f.t, f.source, f.detector, f.hz, f.clarity, f.rms, f.voiced, f.smoothedHz, f.shownMidi, f.targetMidi, f.songTime];

/** A ring buffer of the newest `capacity` frames. */
export function createTraceBuffer({ capacity = DEFAULT_CAPACITY, now = Date.now }: { capacity?: number; now?: () => number } = {}): TraceBuffer {
  let rows: TraceRow[] = [];
  let startedAt = now();
  return {
    record(frame) {
      if (rows.length === 0) startedAt = now();
      rows.push(rowOf(frame));
      if (rows.length > capacity) rows.shift();
    },
    get size() {
      return rows.length;
    },
    snapshot: () => ({ version: 1, started_at: new Date(startedAt).toISOString(), fields: FIELDS, rows: rows.slice() }),
    clear() {
      rows = [];
      startedAt = now();
    },
  };
}

/** One run's trace: records nothing unless `enabled`; `finish()` uploads what was kept and starts afresh. */
export function createTraceSession({ enabled, fetchImpl = fetch, now = Date.now, capacity = DEFAULT_CAPACITY }: TraceSessionOptions): TraceSession {
  const buffer = createTraceBuffer({ capacity, now });
  return {
    record(frame) {
      if (enabled) buffer.record(frame);
    },
    async finish() {
      if (!enabled || buffer.size === 0) return null;
      const trace = buffer.snapshot();
      buffer.clear();
      try {
        const res = await fetchImpl(TRACE_URL, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(trace) });
        if (!res.ok) return { trace, uploaded: false, error: `upload refused (${res.status})` };
        const { trace_id: traceId } = (await res.json()) as { trace_id: string };
        return { trace, uploaded: true, traceId };
      } catch (err) {
        return { trace, uploaded: false, error: err instanceof Error ? err.message : String(err) };
      }
    },
  };
}

/** The trace's rows as named frames. */
export function framesOf(trace: PitchTrace): TraceFrame[] {
  return trace.rows.map((r) => ({
    t: r[0] as number,
    source: r[1] as TraceSource,
    detector: r[2] as string,
    hz: r[3] as number | null,
    clarity: r[4] as number,
    rms: r[5] as number,
    voiced: r[6] as boolean,
    smoothedHz: r[7] as number | null,
    shownMidi: r[8] as number | null,
    targetMidi: r[9] as number | null,
    songTime: r[10] as number | null,
  }));
}

const midiOf = (hz: number): number => 69 + 12 * Math.log2(hz / 440);

/**
 * Replay a trace's raw frequencies through `smooth` (the player's smoothing, or a candidate for it), frame by frame,
 * as the player would have seen them. Counts the jumps (neighbouring voiced frames more than 6 semitones apart) and
 * the dropouts (voiced, then silent, then voiced again) in what the smoothing would have shown.
 */
export function replayTrace(trace: PitchTrace, smooth: (hz: number | null) => number | null = (hz) => hz): Replay {
  const points = framesOf(trace).map((f): ReplayPoint => {
    const shownHz = smooth(f.hz);
    return { t: f.t, hz: f.hz, shownHz, midi: f.hz === null ? null : midiOf(f.hz) };
  });
  let jumps = 0;
  let dropouts = 0;
  let before: number | null = null; // the last voiced pitch
  let silent = false;
  for (const { shownHz } of points) {
    if (shownHz === null) {
      silent = before !== null;
      continue;
    }
    const midi = midiOf(shownHz);
    if (before !== null && Math.abs(midi - before) > JUMP_SEMITONES) jumps++;
    if (silent) dropouts++;
    before = midi;
    silent = false;
  }
  return { points, jumps, dropouts };
}

/** A blob URL for the trace's JSON and the file name to save it under. */
export function traceDownload(trace: PitchTrace, createObjectURL: (blob: Blob) => string = (blob) => URL.createObjectURL(blob)): { url: string; filename: string } {
  const stamp = trace.started_at.replace(/\.\d+Z$/, "").replaceAll(":", "-");
  return { url: createObjectURL(new Blob([JSON.stringify(trace)], { type: "application/json" })), filename: `pitch-trace-${stamp}.json` };
}

/** What the player knows about a frame besides the detector's report. */
export interface FrameContext {
  t: number;
  source: TraceSource;
  songTime: number | null;
  shownMidi: number | null;
  targetMidi: number | null;
}

/** What the microphone side reports for a frame (the pretend singer has no pitch details). */
export interface DetectorFrame {
  midi: number | null;
  hz?: number | null;
  clarity?: number;
  rms?: number;
}

const hzOf = (midi: number): number => 440 * 2 ** ((midi - 69) / 12);

/** One trace frame: the detector's report (`mpm` is the worklet's; the pretend singer has none) and what became of it. */
export function toTraceFrame({ midi, hz = null, clarity = 0, rms = 0 }: DetectorFrame, { t, source, songTime, shownMidi, targetMidi }: FrameContext): TraceFrame {
  return { t, source, detector: source === "fake" ? "fake" : "mpm", hz, clarity, rms, voiced: midi !== null, smoothedHz: midi === null ? null : hzOf(midi), shownMidi, targetMidi, songTime };
}
