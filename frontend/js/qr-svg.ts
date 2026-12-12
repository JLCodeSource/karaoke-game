// Showing a QR code the server drew as an SVG, without ever handing page text to `innerHTML`: the SVG is parsed, checked
// and inserted as a node. The server draws it from our own link, so a refusal means something is wrong, and the page then
// shows no code rather than a risky one.

/** Elements that can run code or load a page inside the SVG (`parsererror` is what a parser puts where the XML broke). */
const REFUSED_ELEMENTS = new Set(["script", "foreignobject", "parsererror"]);

/** The schemes of a link that would run or carry a script (data: can hold a whole page). */
const SCRIPT_SCHEMES = ["javascript:", "data:", "vbscript:"];

/** A value a browser would run as a script link: it ignores spaces, tabs and newlines in the scheme, and its case. */
const runsScript = (value: string): boolean => {
  const bare = value.replace(/[\u0000- ]/g, "").toLowerCase();
  return SCRIPT_SCHEMES.some((scheme) => bare.startsWith(scheme));
};

const SVG_NS = "http://www.w3.org/2000/svg";

/** segno draws its SVG with no `xmlns`, which an XML parser reads as no namespace at all: the page would not draw it. */
const inSvgNamespace = (svg: string): string => (/^\s*<svg\b[^>]*\sxmlns\s*=/.test(svg) ? svg : svg.replace(/^(\s*<svg\b)/, `$1 xmlns="${SVG_NS}"`));

/** An attribute that can run code: an event handler, or a link that carries a script. */
const runsCode = (name: string, value: string): boolean => name.toLowerCase().startsWith("on") || runsScript(value);

function isSafe(el: Element): boolean {
  if (REFUSED_ELEMENTS.has(el.localName.toLowerCase())) return false;
  if (el.getAttributeNames().some((name) => runsCode(name, el.getAttribute(name) ?? ""))) return false;
  return [...el.children].every(isSafe);
}

/** The SVG as a node that is safe to insert, or `null` when it is not an SVG or holds anything that could run. */
export function qrNode(svg: string): Element | null {
  if (!svg) return null; // parsing nothing makes an error page, whose inline style the CSP blocks
  const root = new DOMParser().parseFromString(inSvgNamespace(svg), "image/svg+xml").documentElement;
  return root.localName === "svg" && isSafe(root) ? root : null;
}

/** Replace what is in `target` with the QR code (nothing when the SVG is refused). */
export function showQr(target: HTMLElement, svg: string): void {
  const node = qrNode(svg);
  target.replaceChildren(...(node ? [node] : []));
}
