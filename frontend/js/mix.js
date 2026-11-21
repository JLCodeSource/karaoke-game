// The player's mixer: the backing track, the guide vocals and the singer's own microphone (the monitor), each with
// its own level, remembered in this browser. With Web Audio each channel is a gain node feeding one bus, where the
// key change's pitch shifter can be put in; without it the media elements' own volume is used and there is no monitor.

const KEY = "mixLevels";
const OLD_GUIDE_KEY = "guideVolume"; // the guide slider's level before the mixer
export const LEVELS = Object.freeze({ music: 1, guide: 0, monitor: 0 });

const clamp = (v) => Math.min(1, Math.max(0, v));

/** The remembered levels, defaults for anything missing or broken. */
export function loadLevels(storage = globalThis.localStorage) {
  const levels = { ...LEVELS };
  try {
    const saved = JSON.parse(storage?.getItem(KEY) ?? "null");
    const old = storage?.getItem(OLD_GUIDE_KEY);
    if (saved === null && old !== null && old !== undefined && Number.isFinite(Number(old))) levels.guide = clamp(Number(old));
    if (saved && typeof saved === "object") {
      for (const name of Object.keys(LEVELS)) if (Number.isFinite(saved[name])) levels[name] = clamp(saved[name]);
    }
  } catch {
    // junk or no storage: defaults
  }
  return levels;
}

export function saveLevels(levels, storage = globalThis.localStorage) {
  const tidy = {};
  for (const name of Object.keys(LEVELS)) tidy[name] = clamp(Number(levels[name] ?? LEVELS[name]));
  try {
    storage?.setItem(KEY, JSON.stringify(tidy));
  } catch {
    // storage unavailable: the levels last for this page
  }
}

/**
 * Route `elements.music` (and `elements.guide`, when the song has one) through gain nodes on `context`. Media
 * elements can be attached to a context only once, so make one mixer per page. The monitor is the microphone
 * stream played back through the speakers; it is only connected while its level is above zero.
 */
export function createMixer(context, elements, initial = LEVELS) {
  const levels = { ...LEVELS, ...initial };
  const gains = {};
  const bus = context.createGain(); // music + guide, before the optional pitch shifter
  bus.connect(context.destination);
  let shifter = null;
  for (const name of ["music", "guide"]) {
    if (!elements[name]) continue;
    const gain = context.createGain();
    gain.gain.value = clamp(levels[name]);
    context.createMediaElementSource(elements[name]).connect(gain).connect(bus);
    gains[name] = gain;
  }
  const monitor = context.createGain();
  monitor.gain.value = clamp(levels.monitor);
  let micSource = null;

  const routeMonitor = () => {
    if (!micSource) return;
    micSource.disconnect();
    if (levels.monitor > 0) micSource.connect(monitor).connect(context.destination);
  };

  return {
    canMonitor: true,
    canShift: true,
    context,
    /** Put a node (the key change's pitch shifter) between the song and the speakers, or take it out with null. */
    setShifter(node) {
      bus.disconnect();
      if (shifter && shifter !== node) shifter.disconnect();
      shifter = node;
      if (node) bus.connect(node).connect(context.destination);
      else bus.connect(context.destination);
    },
    levels: () => ({ ...levels }),
    setLevel(name, value) {
      levels[name] = clamp(value);
      if (name === "monitor") {
        monitor.gain.value = levels.monitor;
        routeMonitor();
      } else if (gains[name]) gains[name].gain.value = levels[name];
    },
    attachMic(stream) {
      micSource?.disconnect();
      micSource = context.createMediaStreamSource(stream);
      routeMonitor();
    },
    detachMic() {
      micSource?.disconnect();
      micSource = null;
    },
    async resume() {
      if (context.state === "suspended") await context.resume();
    },
  };
}

/** The fallback mixer when there is no Web Audio: element volumes, no monitor. */
export function createElementMixer(elements, initial = LEVELS) {
  const levels = { ...LEVELS, ...initial };
  const apply = (name) => {
    if (elements[name]) elements[name].volume = clamp(levels[name]);
  };
  apply("music");
  apply("guide");
  return {
    canMonitor: false,
    canShift: false,
    setShifter() {},
    levels: () => ({ ...levels }),
    setLevel(name, value) {
      levels[name] = clamp(value);
      apply(name);
    },
    attachMic() {},
    detachMic() {},
    async resume() {},
  };
}
