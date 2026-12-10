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

export function createStallWatch(now: () => number): StallWatch {
  const seen = new Map<string, { value: number; moved: number }>();
  let stalled = false;
  let wait = STALL_MS;
  let nextTry = 0;
  return {
    get stalled() {
      return stalled;
    },
    sample(counters) {
      const time = now();
      const names = Object.keys(counters);
      if (!names.length) return null;
      let progressing = true;
      let still = false;
      for (const name of seen.keys()) if (!(name in counters)) seen.delete(name);
      for (const name of names) {
        const value = counters[name] ?? 0;
        const last = seen.get(name) ?? { value: 0, moved: time };
        if (value > last.value) seen.set(name, { value, moved: time });
        else {
          seen.set(name, last);
          progressing = false;
          still ||= time - last.moved >= STALL_MS;
        }
      }
      if (stalled && progressing) {
        stalled = false;
        return "recovered";
      }
      if (!stalled && still) {
        stalled = true;
        wait = STALL_MS;
        nextTry = time + wait;
        return "stall";
      }
      if (stalled && time >= nextTry) {
        nextTry = time + wait * 2 > time + RETRY_CAP_MS ? time + RETRY_CAP_MS : time + wait * 2;
        wait *= 2;
        return "retry";
      }
      return null;
    },
    restart: () => seen.clear(),
  };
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
export function mediaCounters(reports: Iterable<MediaStats>, direction: "inbound" | "outbound", kinds: readonly string[]): Record<string, number> {
  const counters: Record<string, number> = Object.fromEntries(kinds.map((kind) => [kind, 0]));
  for (const report of reports) {
    const { type, kind } = report;
    if (type !== `${direction}-rtp` || kind === undefined || !(kind in counters)) continue;
    // a frozen picture can still receive packets: for video received, count the frames that came out
    const count = direction === "outbound" ? report.packetsSent : (kind === "video" ? report.framesDecoded : undefined) ?? report.packetsReceived;
    counters[kind] = count ?? 0;
  }
  return counters;
}
