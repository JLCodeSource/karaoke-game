// Looking up the page's elements by id, with the type the page promises (a missing one is a bug in the page: it throws).

export function byId<T extends HTMLElement = HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`The page has no element #${id}`);
  return el as T;
}

/** Show a line of text in the element with this id, or hide it (and empty it) with null. */
export function say(id: string, text: string | null): void {
  byId(id).hidden = text === null;
  byId(id).textContent = text ?? "";
}

/** A small tag of text (class "badge"): a song's "lyrics", a host's "Host". */
export function makeBadge(text: string): HTMLSpanElement {
  const el = document.createElement("span");
  el.className = "badge";
  el.textContent = text;
  return el;
}

/** A button with its text, its spoken name and what a press does. */
export function makeButton(text: string, label: string, onclick: () => unknown, disabled = false): HTMLButtonElement {
  const el = document.createElement("button");
  el.textContent = text;
  el.setAttribute("aria-label", label);
  el.disabled = disabled;
  el.onclick = onclick;
  return el;
}

/** Show `text` in `el`, touching the page only when it differs (a rewrite repaints the box even with the same text). */
export function setText(el: HTMLElement, text: string): void {
  if (el.textContent !== text) el.textContent = text;
}

/** A small cover image: decoration (the song is named beside it), fetched only when it scrolls into view. */
export function coverImage(src: string, title = ""): HTMLImageElement {
  const img = document.createElement("img");
  img.src = src;
  img.alt = "";
  img.loading = "lazy";
  if (title) img.title = title;
  // art that cannot be read leaves the cell empty, as for a song with none, not the browser's broken-image icon
  img.addEventListener("error", () => img.remove());
  return img;
}

/** A new element with a class and text, either left out when empty. */
export function make<K extends keyof HTMLElementTagNameMap>(tag: K, className = "", text = ""): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  if (className) el.className = className;
  if (text) el.textContent = text;
  return el;
}

/** Whether a key press is not the page's to handle: it goes with a modifier (the browser's), or the element it lands on
 * (a tag matching `ownedBy`) uses it itself. */
export function keyIsTaken(event: KeyboardEvent, ownedBy: RegExp): boolean {
  return event.altKey || event.ctrlKey || event.metaKey || ownedBy.test((event.target as Element | null)?.tagName ?? "");
}
