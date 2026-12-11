// Which microphone this phone sings into.

/** The sound as the microphone hears it: the browser's call processing bends a sung pitch. */
export const RAW_AUDIO = { echoCancellation: false, noiseSuppression: false, autoGainControl: false } as const;

export interface Mic {
  id: string;
  label: string;
}

/** How good each kind of plugged-in mic is to sing into, best first. A Bluetooth headset's mic records at call quality,
 * so a clip mic or a wired headset beats it. Android's "Headset earpiece" is the phone's own, and matches none. */
const KINDS: readonly RegExp[] = [/usb|wireless|lavalier/i, /wired|external/i, /bluetooth/i];

/** The microphones among the browser's devices; its "default" entry only repeats one of them. */
export function listMics(devices: readonly MediaDeviceInfo[]): Mic[] {
  return devices
    .filter((d) => d.kind === "audioinput" && d.deviceId && d.deviceId !== "default")
    .map((d, index) => ({ id: d.deviceId, label: d.label || `Microphone ${index + 1}` }));
}

/** The id of the microphone to use, or null to leave the browser's choice. */
export function chooseMic(mics: readonly Mic[], saved: string | null): string | null {
  if (saved && mics.some((mic) => mic.id === saved)) return saved;
  for (const kind of KINDS) {
    const found = mics.find((mic) => kind.test(mic.label));
    if (found) return found.id;
  }
  return null;
}
