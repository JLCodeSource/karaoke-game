// The player the party screen starts for each turn. play-start.ts says which one (it loads app.js, which the party
// screen's own script need not import); tests say a pretend one.

export interface PartyPlayer {
  /** Play the turn at `search` (`?id=...&tv=1`) in the stage, in place of what was playing. */
  start(search: string): Promise<void>;
  /** Let go of what was playing. */
  stop(): Promise<void>;
}

const nobody: PartyPlayer = { start: async () => {}, stop: async () => {} };
let player: PartyPlayer = nobody;

/** The player the party screen starts turns with. */
export function usePlayer(chosen: PartyPlayer): void {
  player = chosen;
}

/** Start a turn's song. */
export function startTurn(search: string): Promise<void> {
  return player.start(search);
}

/** Stop the song that was playing. */
export function stopTurn(): Promise<void> {
  return player.stop();
}
