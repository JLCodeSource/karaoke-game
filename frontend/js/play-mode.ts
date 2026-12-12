// The playing page's two modes, both in player.html: solo (one person at this device) and party (the night's screen,
// which runs the player in its frame). tv.html is the party screen's old address and goes to player.html in party mode.
export type PlayMode = "solo" | "party";

/** The mode the address asks for. */
export function playMode(search: string): PlayMode {
  return new URLSearchParams(search).get("mode") === "party" ? "party" : "solo";
}

/** Whether this address is the party screen itself: party mode, and not the song inside its frame (`tv=1`). */
export function partyScreen(search: string): boolean {
  const params = new URLSearchParams(search);
  return params.get("mode") === "party" && !params.has("tv");
}

/** Where tv.html, the party screen's old address, goes: player.html in party mode, with the query and hash it had. */
export function partyAddress(search: string, hash: string): string {
  const params = new URLSearchParams(search);
  params.delete("mode");
  const rest = params.toString();
  return `player.html?mode=party${rest ? `&${rest}` : ""}${hash}`;
}
