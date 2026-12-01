// Keeping a performance as one video, made on the TV page: the singer's camera, their voice and the backing track, with
// the lyrics and score on top when the singer asked. See tv-recording.test.ts for how the parts come together.

import type { TakeResult } from "./recordings.js";

/** What goes into a performance's video. */
export interface PerformanceParts {
  /** The phone's stream: its camera and its microphone. */
  singer: MediaStream;
  /** The song's sound (the player's mix), or null when it cannot be had: the video then has the singer's voice only. */
  backing: MediaStream | null;
  /** The lyrics and score as an image (the player's canvas), drawn over the picture; null for a plain camera picture. */
  overlay: (() => CanvasImageSource | null) | null;
}

export interface ComposeContext2D {
  fillStyle: string | CanvasGradient | CanvasPattern;
  fillRect(x: number, y: number, w: number, h: number): void;
  drawImage(image: CanvasImageSource, dx: number, dy: number, dw: number, dh: number): void;
}

export interface ComposeCanvas {
  width: number;
  height: number;
  getContext(kind: "2d"): ComposeContext2D | null;
  captureStream(fps: number): MediaStream;
}

export interface ComposeVideo {
  videoWidth: number;
  videoHeight: number;
  play(): Promise<void>;
  pause(): void;
}

export interface ComposeAudio {
  createMediaStreamSource(stream: MediaStream): { connect(node: unknown): void };
  createMediaStreamDestination(): { stream: MediaStream };
  close(): Promise<void>;
}

/** The browser pieces the composer uses, replaceable in tests. */
export interface ComposerEnv {
  RecorderImpl?: typeof MediaRecorder;
  makeCanvas?: () => ComposeCanvas;
  makeVideo?: (stream: MediaStream) => ComposeVideo;
  makeAudio?: () => ComposeAudio;
  makeStream?: (tracks: MediaStreamTrack[]) => MediaStream;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
}

export interface PerformanceRecorder {
  start(): Promise<void>;
  stop(): Promise<TakeResult>;
}

export const FRAME_WIDTH = 960;
export const FRAME_HEIGHT = 540;
export const FRAME_RATE = 24;
export const VIDEO_BITS_PER_SECOND = 1_500_000;

export function createPerformanceRecorder(_parts: PerformanceParts, _env: ComposerEnv = {}): PerformanceRecorder {
  return { start: async () => {}, stop: async () => ({ blob: new Blob(), offsetMs: 0 }) };
}
