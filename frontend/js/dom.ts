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
