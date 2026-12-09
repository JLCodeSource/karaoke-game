// The TV desk's client (tv_desk.py): the TV hears how many remotes there are and when a mic code was asked for; a remote
// says it is here, asks for a mic code, or leaves.

/** What the desk knows: how many remotes are connected, and the number of the latest ask for a mic code. */
export interface DeskState {
  remotes: number;
  mic: number;
}

/** How often a remote says it is still here: well inside the desk's 45 seconds of memory. */
export const BEAT_MS = 15_000;

export interface WatchOptions {
  base?: string;
  EventSourceImpl?: typeof EventSource | null | undefined;
}

/** A count that can be on a screen: a whole number, never negative. */
const isCount = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value >= 0;

/** The desk's state from an event's data, or null when it is not a pair of whole numbers. */
function parseState(data: string): DeskState | null {
  let body: unknown;
  try {
    body = JSON.parse(data);
  } catch {
    return null;
  }
  const { remotes, mic } = (body ?? {}) as { remotes?: unknown; mic?: unknown };
  return isCount(remotes) && isCount(mic) ? { remotes, mic } : null;
}

/** The TV's side: call `onState` with the desk's state now and on every change; returns a function that stops. */
export function watchDesk(onState: (state: DeskState) => void, { base = "", EventSourceImpl = globalThis.EventSource }: WatchOptions = {}): () => void {
  if (!EventSourceImpl) return () => {};
  const source = new EventSourceImpl(`${base}/api/v1/tv/events`);
  source.addEventListener("tv", (event) => {
    const state = parseState((event as MessageEvent<string>).data);
    if (state) onState(state);
  });
  return () => source.close();
}

export interface DeskSeat {
  /** Ask the TV to show a mic code. */
  askMic(): Promise<void>;
  /** Tell the TV this remote is gone, and stop saying it is here. */
  leave(): Promise<void>;
}

export interface SeatOptions {
  base?: string;
  fetchImpl?: typeof fetch;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
  makeId?: () => string;
}

/** A remote's side: take a seat at the desk (say so now, and keep saying so until it leaves). */
export function joinDesk({
  base = "",
  fetchImpl = (input, init) => fetch(input, init),
  setTimer = (fn, ms) => setTimeout(fn, ms),
  clearTimer = (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
  makeId = () => crypto.randomUUID().replaceAll("-", ""),
}: SeatOptions = {}): DeskSeat {
  const id = makeId();
  let timer: unknown = null;
  let left = false;
  /** One request to the desk; a desk that cannot be reached is not the remote's problem (the queue still works). */
  const send = async (method: string, path: string): Promise<void> => {
    try {
      await fetchImpl(`${base}/api/v1/tv/${path}`, { method });
    } catch {
      /* offline: the next beat tries again */
    }
  };
  const beat = (): void => {
    if (left) return;
    void send("PUT", `remotes/${id}`);
    timer = setTimer(beat, BEAT_MS);
  };
  beat();
  return {
    askMic: () => send("POST", "mic"),
    async leave() {
      left = true;
      if (timer !== null) clearTimer(timer);
      timer = null;
      await send("DELETE", `remotes/${id}`);
    },
  };
}
