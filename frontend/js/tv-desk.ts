// The TV desk's client (tv_desk.py): the TV hears how many remotes there are and when a mic code was asked for; a remote
// says it is here, asks for a mic code, or leaves. (Stub: filled in by the next commit.)

/** What the desk knows: how many remotes are connected, and the number of the latest ask for a mic code. */
export interface DeskState {
  remotes: number;
  mic: number;
}

export interface WatchOptions {
  base?: string;
  EventSourceImpl?: typeof EventSource | null | undefined;
}

/** The TV's side: call `onState` with the desk's state now and on every change; returns a function that stops. */
export function watchDesk(onState: (state: DeskState) => void, options: WatchOptions = {}): () => void {
  void onState;
  void options;
  return () => {};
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

/** A remote's side: take a seat at the desk (say so now, and keep saying so). */
export function joinDesk(options: SeatOptions = {}): DeskSeat {
  void options;
  return { askMic: async () => {}, leave: async () => {} };
}
