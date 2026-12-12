// Which page a TV player reports to and takes its controls from: the page that frames it, or, in the party screen, the
// party screen's own page (the player runs in it).

let chosen: { search: string; parent: object | null } | null = null;

/** The player now running is for `search`'s turn, and its TV page is `parent` (null: a player of its own). */
export function setFraming(search: string, parent: object | null): void {
  chosen = { search, parent };
}

/** The player's address and the page its hooks reach: what `setFraming` chose, else this page's own query and its frame's parent. */
export function framing(): { search: string; parent: object | null } {
  return chosen ?? { search: location.search, parent: window.parent !== window ? window.parent : null };
}
