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

export const FIELDS: readonly string[] = [];
export const TRACE_URL = "/api/v1/debug/pitch-traces";

export function traceRequested(_search: string): boolean {
  return false;
}

export function createTraceBuffer(_options: { capacity?: number; now?: () => number } = {}): TraceBuffer {
  return { record: () => {}, size: 0, snapshot: () => ({ version: 1, started_at: "", fields: [], rows: [] }), clear: () => {} };
}

export function createTraceSession(_options: TraceSessionOptions): TraceSession {
  return { record: () => {}, finish: async () => null };
}

export function framesOf(_trace: PitchTrace): TraceFrame[] {
  return [];
}

export function replayTrace(_trace: PitchTrace, _smooth: (hz: number | null) => number | null = (hz) => hz): Replay {
  return { points: [], jumps: 0, dropouts: 0 };
}

export function traceDownload(_trace: PitchTrace, _createObjectURL: (blob: Blob) => string = URL.createObjectURL): { url: string; filename: string } {
  return { url: "", filename: "" };
}
