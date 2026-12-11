// Which microphone this phone sings into.

export interface Mic {
  id: string;
  label: string;
}

/** The microphones among the browser's devices. */
export function listMics(_devices: readonly MediaDeviceInfo[]): Mic[] {
  return [];
}

/** The id of the microphone to use, or null to leave the browser's choice. */
export function chooseMic(_mics: readonly Mic[], _saved: string | null): string | null {
  return null;
}
