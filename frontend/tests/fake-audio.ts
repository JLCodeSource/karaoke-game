// Web Audio stand-ins for the player page's tests: a context that makes inert nodes, and an AudioWorkletNode that
// plays both worklets the page uses (the pitch detector, which the test feeds by hand, and the key shifter, which
// answers its few calls). Nothing here makes sound.
import { setGlobal } from "./fake-dom.ts";

class FakeParam {
  value = 1;
  setValueAtTime(): void {}
  exponentialRampToValueAtTime(): void {}
}

class FakeNode {
  gain = new FakeParam();
  frequency = new FakeParam();
  connect<T>(target: T): T {
    return target;
  }
  disconnect(): void {}
  start(): void {}
  stop(): void {}
}

export class FakeAudioContext {
  static all: FakeAudioContext[] = [];
  static initial = "running";
  state = FakeAudioContext.initial;
  sampleRate = 48000;
  currentTime = 0;
  outputLatency = 0;
  baseLatency = 0;
  destination = new FakeNode();
  resumed = 0;
  closed = 0;
  modules: string[] = [];
  audioWorklet = { addModule: async (url: string | URL) => void this.modules.push(String(url)) };
  constructor() {
    FakeAudioContext.all.push(this);
  }
  async resume(): Promise<void> {
    this.resumed++;
    this.state = "running";
  }
  async close(): Promise<void> {
    this.closed++;
  }
  createGain = () => new FakeNode();
  createOscillator = () => new FakeNode();
  createMediaElementSource = () => new FakeNode();
  createMediaStreamSource = () => new FakeNode();
}

type Message = { data: unknown };

/** The pitch detector's worklet node, or the key shifter's, by the name the page asks for. */
export class FakeWorkletNode extends FakeNode {
  static all: FakeWorkletNode[] = [];
  /** Make the key shifter's node refuse to be made, as a browser without AudioWorklet does. */
  static refuseShifter = false;
  /** Keep the shifter's `latency()` answer back until `releaseLatency()`. */
  static holdLatency = false;
  private static held: (() => void)[] = [];
  static get pitch(): FakeWorkletNode {
    const node = FakeWorkletNode.all.filter((n) => n.name === "pitch-worklet").at(-1);
    if (!node) throw new Error("no pitch worklet was made");
    return node;
  }
  static releaseLatency(): void {
    FakeWorkletNode.held.splice(0).forEach((fn) => fn());
  }
  name: string;
  port: { onmessage: ((message: Message) => void) | null; postMessage(message: unknown[]): void };
  /** What the shifter was asked, in order. */
  calls: unknown[][] = [];
  constructor(_context: unknown, name: string) {
    super();
    if (FakeWorkletNode.refuseShifter && name === "signalsmith-stretch") throw new Error("no AudioWorklet");
    this.name = name;
    FakeWorkletNode.all.push(this);
    this.port = {
      onmessage: null,
      postMessage: ([id, key, ...args]) => {
        this.calls.push([key, ...args]);
        const answer = () => this.port.onmessage?.({ data: [id, key === "latency" ? 0.05 : undefined] });
        if (key === "latency" && FakeWorkletNode.holdLatency) FakeWorkletNode.held.push(answer);
        else queueMicrotask(answer);
      },
    };
    queueMicrotask(() => {
      if (name === "pitch-worklet") this.say({ type: "ready", delaySeconds: 0.04 });
      else this.port.onmessage?.({ data: ["ready", { start: 0, schedule: 1, latency: 0 }] });
    });
  }
  /** The detector reports. */
  say(data: unknown): void {
    this.port.onmessage?.({ data });
  }
  /** The detector hears this note (MIDI), or silence. */
  hear(midi: number | null, rms = 0.2): void {
    this.say({ type: "pitch", hz: midi === null ? null : 440 * 2 ** ((midi - 69) / 12), clarity: 0.9, rms, contextTime: 0 });
  }
}

/** `new Audio()` for the silent element that keeps a phone's stream flowing. */
export class FakeAudio {
  srcObject: unknown = null;
  muted = false;
  play(): Promise<void> {
    return Promise.reject(new Error("autoplay"));
  }
}

/** A MediaRecorder that records nothing and stops at once. */
export class FakeRecorder {
  static isTypeSupported(): boolean {
    return true;
  }
  ondataavailable: ((event: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  mimeType = "audio/webm";
  start(): void {}
  stop(): void {
    this.ondataavailable?.({ data: new Blob(["x"]) });
    this.onstop?.();
  }
}

/** Install the page's audio globals (the microphone given by `getUserMedia`, or refused when it is null). */
export function installAudio(microphone: MediaStream | null): void {
  setGlobal("AudioContext", FakeAudioContext);
  setGlobal("AudioWorkletNode", FakeWorkletNode);
  setGlobal("Audio", FakeAudio);
  setGlobal("MediaRecorder", FakeRecorder);
  setGlobal("navigator", {
    mediaDevices: {
      getUserMedia: async () => {
        if (!microphone) throw new Error("Permission denied");
        return microphone;
      },
    },
  });
}
