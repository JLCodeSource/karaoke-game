// Microphone capture: getUserMedia -> AudioWorklet (services/frame-capture.js) -> YIN (pitch.js).
// Browser-only; the maths lives in pitch.js and score.js, which are unit tested.
import { detectPitch, createSmoother, rms } from "./pitch.js";

const FRAME_SIZE = 2048;
const HOP = 1024;

/**
 * Start listening. `onFrame({ midi, hz, clarity, rms, contextTime })` runs about 20-45 times a second;
 * midi is null when the singer is silent or no pitch is clear. Resolves to { stop, sampleRate }.
 * Echo cancellation, noise suppression and gain control are off: they distort the pitch.
 */
export async function startMic(onFrame, { deviceId } = {}) {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { deviceId: deviceId ? { exact: deviceId } : undefined, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
  });
  const context = new AudioContext({ latencyHint: "interactive" });
  if (context.state === "suspended") await context.resume();
  await context.audioWorklet.addModule(new URL("../services/frame-capture.js", import.meta.url));
  const source = context.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(context, "frame-capture", {
    numberOfOutputs: 0,
    processorOptions: { frameSize: FRAME_SIZE, hop: HOP },
  });
  const smooth = createSmoother(3);
  node.port.onmessage = ({ data }) => {
    const level = rms(data.frame);
    const found = detectPitch(data.frame, context.sampleRate);
    const midi = smooth(found ? found.midi : null);
    onFrame({ midi, hz: found?.hz ?? null, clarity: found?.clarity ?? 0, rms: level, contextTime: data.contextTime });
  };
  source.connect(node);
  return {
    sampleRate: context.sampleRate,
    // The window ends "now" but is centred half a frame earlier; add it to the calibrated latency.
    windowDelay: FRAME_SIZE / 2 / context.sampleRate,
    async stop() {
      node.port.onmessage = null;
      source.disconnect();
      stream.getTracks().forEach((track) => track.stop());
      await context.close();
    },
  };
}

/** Play `count` short clicks `interval` seconds apart on a fresh context; resolves to their start times on the performance.now()/1000 clock (accurate to the scheduling jitter, a few ms). */
export async function playClicks({ count = 4, interval = 0.8, lead = 0.6 } = {}) {
  const context = new AudioContext();
  if (context.state === "suspended") await context.resume();
  const times = [];
  for (let i = 0; i < count; i++) {
    const at = context.currentTime + lead + i * interval;
    const osc = context.createOscillator();
    const gain = context.createGain();
    osc.frequency.value = 1000;
    gain.gain.setValueAtTime(0.4, at);
    gain.gain.exponentialRampToValueAtTime(0.001, at + 0.08);
    osc.connect(gain).connect(context.destination);
    osc.start(at);
    osc.stop(at + 0.1);
    times.push(performance.now() / 1000 + lead + i * interval);
  }
  setTimeout(() => context.close(), (lead + count * interval + 0.5) * 1000);
  return times;
}
