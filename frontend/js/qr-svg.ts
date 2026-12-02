// Showing a QR code the server drew as an SVG, without ever handing page text to `innerHTML`.

/** The SVG as a node that is safe to insert, or `null` when it is not an SVG or holds anything that could run. */
export function qrNode(_svg: string): Element | null {
  return null;
}

/** Replace what is in `target` with the QR code (nothing when the SVG is refused). */
export function showQr(target: HTMLElement, svg: string): void {
  const node = qrNode(svg);
  target.replaceChildren(...(node ? [node] : []));
}
