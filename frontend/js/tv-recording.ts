// Keeping a performance as one video, made on the TV page: the singer's camera, their voice and the backing track, with
// the lyrics and score on top when the singer asked. See tv-recording.test.ts for how the parts come together.

import { VOICE_BOOST, VOICE_DEFAULT, connectVoice, loadVoiceLevel } from "./voice-stage.js";
import type { RecordingRequest, RecordingState } from "./phone.js";
import { createRecorder, uploadTurnVideo, type TakeResult } from "./recordings.js";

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
  /** The singer's voice into `to` through the voice's stages; without it the voice is mixed in as it comes. */
  connectVoice?(from: MediaStream, to: unknown): void;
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

function defaultAudio(): ComposeAudio {
  const context = new AudioContext();
  return {
    createMediaStreamSource(stream) {
      const source = context.createMediaStreamSource(stream);
      return { connect: (to) => void source.connect(to as AudioNode) };
    },
    createMediaStreamDestination: () => context.createMediaStreamDestination(),
    connectVoice(from, to) {
      const gain = connectVoice(context, context.createMediaStreamSource(from), to as AudioNode);
      gain.gain.value = (loadVoiceLevel() || VOICE_DEFAULT) * VOICE_BOOST; // turned off for the room, still recorded
    },
    close: () => context.close(),
  };
}

const OVERLAY_SHARE = 0.4; // the most of the picture the lyrics and score may cover, from the bottom

const defaultCanvas = (): ComposeCanvas => document.createElement("canvas");

function defaultVideo(stream: MediaStream): ComposeVideo {
  const video = document.createElement("video");
  video.muted = true; // the voice reaches the recording through the audio graph, never through this element
  video.playsInline = true;
  video.srcObject = stream;
  return video;
}

/** Draw `image` over the frame's whole width at the bottom, as tall as its own shape asks but no more than the share. */
function drawOverlay(ctx: ComposeContext2D, image: CanvasImageSource): void {
  const { width = 0, height = 0 } = image as { width?: number; height?: number };
  const tall = width > 0 && height > 0 ? Math.min(FRAME_HEIGHT * OVERLAY_SHARE, (FRAME_WIDTH * height) / width) : FRAME_HEIGHT * OVERLAY_SHARE;
  ctx.drawImage(image, 0, FRAME_HEIGHT - tall, FRAME_WIDTH, tall);
}

/** The camera fills the frame (cropped, never stretched). */
function drawCamera(ctx: ComposeContext2D, video: ComposeVideo): void {
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, FRAME_WIDTH, FRAME_HEIGHT);
  if (video.videoWidth === 0 || video.videoHeight === 0) return; // no picture yet
  const scale = Math.max(FRAME_WIDTH / video.videoWidth, FRAME_HEIGHT / video.videoHeight);
  const w = video.videoWidth * scale;
  const h = video.videoHeight * scale;
  ctx.drawImage(video as unknown as CanvasImageSource, (FRAME_WIDTH - w) / 2, (FRAME_HEIGHT - h) / 2, w, h);
}

/**
 * One video of a performance, made in the browser with nothing for the server to re-encode. The singer's camera is drawn
 * on a canvas (with the player's lyrics and score over it when asked); the canvas's picture and one mix of the singer's
 * voice and the backing go to a single MediaRecorder. Canvas and Web Audio mixing work the same in Chrome and Firefox,
 * which recording the separate streams would not (a stream's tracks cannot be burned into one picture, and a recorder
 * given two audio tracks keeps only the first).
 */
export function createPerformanceRecorder(parts: PerformanceParts, env: ComposerEnv = {}): PerformanceRecorder {
  const {
    RecorderImpl,
    makeCanvas = defaultCanvas,
    makeVideo = defaultVideo,
    makeAudio = defaultAudio,
    makeStream = (tracks) => new MediaStream(tracks),
    setTimer = (fn, ms) => setInterval(fn, ms),
    clearTimer = (handle) => clearInterval(handle as ReturnType<typeof setInterval>),
  } = env;
  let stop: () => Promise<TakeResult> = async () => {
    throw new Error("The recording has not started");
  };
  return {
    async start() {
      const canvas = makeCanvas();
      canvas.width = FRAME_WIDTH;
      canvas.height = FRAME_HEIGHT;
      const ctx = canvas.getContext("2d");
      if (!ctx) throw new Error("This browser cannot draw the recording (no 2D canvas).");
      const camera = makeVideo(makeStream(parts.singer.getVideoTracks()));
      await camera.play();
      const audio = makeAudio();
      const mix = audio.createMediaStreamDestination();
      for (const stream of [parts.singer, parts.backing]) {
        if (!stream || stream.getAudioTracks().length === 0) continue;
        if (stream === parts.singer && audio.connectVoice) audio.connectVoice(stream, mix);
        else audio.createMediaStreamSource(stream).connect(mix);
      }
      const picture = canvas.captureStream(FRAME_RATE);
      const recorder = createRecorder(makeStream([...picture.getVideoTracks(), ...mix.stream.getAudioTracks()]), {
        video: true,
        videoBitsPerSecond: VIDEO_BITS_PER_SECOND,
        ...(RecorderImpl ? { RecorderImpl } : {}),
      });
      const draw = (): void => {
        drawCamera(ctx, camera);
        const overlay = parts.overlay?.();
        if (overlay) drawOverlay(ctx, overlay);
      };
      const timer = setTimer(draw, Math.round(1000 / FRAME_RATE));
      recorder.start();
      stop = async () => {
        clearTimer(timer);
        const take = await recorder.stop();
        picture.getTracks().forEach((track) => track.stop());
        camera.pause();
        await audio.close();
        return { blob: take.blob, offsetMs: 0 }; // the backing is in the video itself: nothing to line up
      };
    },
    stop: () => stop(),
  };
}

/** Where the singer's say-so stands (see phone.ts): "off" is the way every performance starts. */
export type ConsentState = RecordingState;

/** The queued turn being sung, as the queue gives it. */
export interface KeptTurn {
  entry_id: string;
  song_id: string;
  /** A signed-in singer queued it for themself: the server keeps its video for them. Otherwise it keeps none. */
  has_account?: boolean;
}

export interface PerformanceKeeperOptions {
  /** Whether a host is signed in on this TV: the server keeps a turn's video only from a host's TV. */
  hostOnTv: () => Promise<boolean>;
  /** The song's sound, when the player can offer it. */
  backing: () => MediaStream | null;
  /** The player's lyrics and score, as an image. */
  overlay: () => CanvasImageSource | null;
  /** Told whenever the state changes, so the phone can show it. */
  onState: (state: ConsentState) => void;
  compose?: typeof createPerformanceRecorder;
  upload?: typeof uploadTurnVideo;
}

export interface PerformanceKeeper {
  /** A new turn begins, or none: whatever was being kept is dropped and consent starts over at "off". */
  turn(next: KeptTurn | null): void;
  /** The singer's stream (camera and voice), or null when there is none. */
  singer(stream: MediaStream | null): void;
  /** The singer agrees or withdraws; the state it leads to. */
  request(request: RecordingRequest): Promise<ConsentState>;
  /** The song is playing: the recording begins if the singer agreed and their camera is there. */
  playing(): Promise<void>;
  /** The song has ended: the video is sent for the turn's account; false when nothing was kept or it could not be saved. */
  ended(): Promise<boolean>;
  state(): ConsentState;
}

export function createPerformanceKeeper({ hostOnTv, backing, overlay, onState, compose = createPerformanceRecorder, upload = uploadTurnVideo }: PerformanceKeeperOptions): PerformanceKeeper {
  let current: KeptTurn | null = null;
  let stream: MediaStream | null = null;
  let consent: RecordingRequest | null = null;
  let state: ConsentState = "off";
  let recorder: PerformanceRecorder | null = null;
  let songPlaying = false; // the song of this turn has begun (the singer may join, and agree, after that)
  const set = (next: ConsentState): void => {
    if (next === state) return;
    state = next;
    onState(next);
  };
  /** Stop a recording in progress and throw it away, and take the singer's say-so back. */
  const abandon = (): void => {
    recorder?.stop().catch(() => {});
    recorder = null;
    consent = null;
    set("off");
  };
  const playing = async (): Promise<void> => {
    songPlaying = true;
    if (!consent || !stream || recorder || current === null || stream.getVideoTracks().length === 0) return;
    const made = compose({ singer: stream, backing: backing(), overlay: consent.overlay ? overlay : null });
    recorder = made;
    try {
      await made.start();
    } catch {
      if (recorder === made) recorder = null;
      abandon(); // it did not start: the phone must not go on saying it is recording
    }
  };
  return {
    turn(next) {
      abandon();
      songPlaying = false;
      current = next;
    },
    singer(next) {
      stream = next;
      if (next && consent && songPlaying) void playing(); // the camera came after the say-so
    },
    async request(request) {
      if (!request.on) {
        abandon();
        return state;
      }
      // a host vouches for this TV; the turn's account keeps the video
      const refused: ConsentState | null = !(await hostOnTv()) ? "needs-host" : current?.has_account ? null : "needs-account";
      consent = refused ? null : request;
      set(refused ?? "on");
      if (!refused && songPlaying) await playing(); // agreed once the song was going: from now on
      return state;
    },
    playing,
    async ended() {
      const made = recorder;
      const turn = current;
      songPlaying = false;
      recorder = null;
      consent = null;
      set("off");
      if (!made || turn === null) return false;
      try {
        const { blob, offsetMs } = await made.stop();
        await upload(turn.entry_id, blob, { offsetMs });
        return true;
      } catch {
        return false; // the score is saved either way; a missing video is not worth an error
      }
    },
    state: () => state,
  };
}
