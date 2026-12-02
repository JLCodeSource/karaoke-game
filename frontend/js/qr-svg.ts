// Showing a QR code the server drew as an SVG, without ever handing page text to `innerHTML`: the SVG is parsed, checked
// and inserted as a node. The server draws it from our own link, so a refusal means something is wrong, and the page then
// shows no code rather than a risky one.

/** Elements that can run code or load a page inside the SVG (`parsererror` is what a parser puts where the XML broke). */
const REFUSED_ELEMENTS = new Set(["script", "foreignobject", "parsererror"]);

/** A value a browser would run as a script link: it ignores spaces, tabs and newlines in the scheme, and its case. */
const runsScript = (value: string): boolean => value.replace(/[\u0000- ]/g, "").toLowerCase().startsWith("javascript:");

function isSafe(el: Element): boolean {
  if (REFUSED_ELEMENTS.has(el.localName.toLowerCase())) return false;
  for (const name of el.getAttributeNames()) {
    if (name.toLowerCase().startsWith("on") || runsScript(el.getAttribute(name) ?? "")) return false;
  }
  return [...el.children].every(isSafe);
}

/** The SVG as a node that is safe to insert, or `null` when it is not an SVG or holds anything that could run. */
export function qrNode(svg: string): Element | null {
  const root = new DOMParser().parseFromString(svg, "image/svg+xml").documentElement;
  return root.localName === "svg" && isSafe(root) ? root : null;
}

/** Replace what is in `target` with the QR code (nothing when the SVG is refused). */
export function showQr(target: HTMLElement, svg: string): void {
  const node = qrNode(svg);
  target.replaceChildren(...(node ? [node] : []));
}
