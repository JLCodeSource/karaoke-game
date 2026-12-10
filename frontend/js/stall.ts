// Is a phone's media still moving? Both ends sample the counters of the call (packets, frames) and this says when one of
// them has stood still too long, and when they all move again.

/** How long a counter may stand still before the stream counts as stalled. */
export const STALL_MS = 4000;
/** How often the ends sample their counters. */
export const CHECK_MS = 1000;
/** The longest wait between two tries at getting a stalled stream going again. */
export const RETRY_CAP_MS = 30_000;

/** "stall": newly stalled; "retry": still stalled, try again; "recovered": everything moves again. */
export type StallEvent = "stall" | "retry" | "recovered" | null;

export interface StallWatch {
  readonly stalled: boolean;
  /** The counters now, by name ("audio", "video"); those left out are not expected. */
  sample(counters: Readonly<Record<string, number>>): StallEvent;
  /** The call has been replaced: its counters start again from nothing. */
  restart(): void;
}

export function createStallWatch(_now: () => number): StallWatch {
  return { stalled: false, sample: () => null, restart: () => {} };
}

/** One entry of RTCPeerConnection.getStats() that mediaCounters reads. */
export interface MediaStats {
  type: string;
  kind?: string;
  packetsReceived?: number;
  framesDecoded?: number;
  packetsSent?: number;
}

/** The counters of the `kinds` expected to be flowing, one way; a kind with no report yet counts 0. */
export function mediaCounters(_reports: Iterable<MediaStats>, _direction: "inbound" | "outbound", _kinds: readonly string[]): Record<string, number> {
  return {};
}
