// Microphone capture: getUserMedia -> AudioWorklet (services/pitch-worklet.js), which decimates, windows and runs
// the McLeod pitch method itself, so nothing but small { hz, clarity, rms } messages reach the main thread.
// Browser-only; the signal processing is unit tested through the worklet file's exports.

const midiOf = (hz) => 69 + 12 * Math.log2(hz / 440);

/**
 * Start listening. `onFrame({ midi, hz, clarity, rms, contextTime })` runs about 100 times a second; midi and hz
 * are null when the singer is silent or no pitch is clear. Resolves to { stop, sampleRate, windowDelay }, where
 * windowDelay is how long after a sound its report arrives (add it to the calibrated latency).
 * Echo cancellation, noise suppression and gain control are off: they distort the pitch.
 */
export async function startMic(onFrame, { deviceId, stream: given } = {}) {
  // `stream`: a MediaStream from elsewhere (a phone over WebRTC) instead of this device's microphone
  const stream = given ?? await navigator.mediaDevices.getUserMedia({
    audio: { deviceId: deviceId ? { exact: deviceId } : undefined, echoCancellation: false, noiseSuppression: false, autoGainControl: false },
  });
  const context = new AudioContext({ latencyHint: "interactive" });
  if (context.state === "suspended") await context.resume();
  // Chrome only delivers a remote stream's audio to Web Audio once it is also attached to a (silent) media element
  const keepAlive = given ? Object.assign(new Audio(), { srcObject: stream, muted: true }) : null;
  keepAlive?.play().catch(() => {});
  await context.audioWorklet.addModule(new URL("../services/pitch-worklet.js", import.meta.url));
  const source = context.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(context, "pitch-worklet", { numberOfOutputs: 0 });
  let windowDelay = 0.03; // replaced by the worklet's own figure as soon as it reports in
  const ready = new Promise((resolve) => {
    node.port.onmessage = ({ data }) => {
      if (data.type === "ready") {
        windowDelay = data.delaySeconds;
        resolve();
      } else if (data.type === "pitch") {
        const { hz, clarity, rms, contextTime } = data;
        onFrame({ midi: hz === null ? null : midiOf(hz), hz, clarity, rms, contextTime });
      }
    };
    setTimeout(resolve, 2000); // never wait forever for the greeting
  });
  source.connect(node);
  await ready;
  return {
    sampleRate: context.sampleRate,
    stream, // for the mixer's monitor (hearing yourself through the speakers)
    get windowDelay() {
      return windowDelay;
    },
    async stop() {
      node.port.onmessage = null;
      source.disconnect();
      if (keepAlive) keepAlive.srcObject = null;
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
