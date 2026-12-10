// Shared by the browser tests that check a QR code on screen: reads a screenshot (PNG bytes) the way a phone would.
import jsQR from "jsqr";
import { PNG } from "pngjs";

/** The text a QR code in the PNG decodes to, or null when no code can be read (cropped, too small, blurred). */
export function decodeQr(png) {
  const { data, width, height } = PNG.sync.read(png);
  return jsQR(new Uint8ClampedArray(data), width, height)?.data ?? null;
}

/** Screenshot a Playwright locator and decode the QR code in it. */
export async function decodeQrIn(locator) {
  return decodeQr(await locator.screenshot());
}

/**
 * Throw unless the QR code at `locator` is whole: inside `view` (the page's viewport), square, at least `minWidth` px wide
 * so it scans across a room, and decoding to `expected` from a screenshot. `what` names it in the error.
 */
export async function expectQr(locator, view, { minWidth, expected, what }) {
  const box = await locator.boundingBox();
  if (!box) throw new Error(`${what}: no QR code on screen`);
  console.log(`${what}: QR drawn at ${box.width}x${box.height}px`);
  if (Math.abs(box.width - box.height) > 1) throw new Error(`${what}: the QR code is not square (${box.width}x${box.height})`);
  if (box.width < minWidth) throw new Error(`${what}: the QR code is only ${box.width}px wide`);
  if (box.x < 0 || box.y < 0 || box.x + box.width > view.width || box.y + box.height > view.height) throw new Error(`${what}: the QR code runs off the screen`);
  const read = await decodeQrIn(locator);
  if (!read) throw new Error(`${what}: the QR code cannot be read (cropped?)`);
  if (read !== expected) throw new Error(`${what}: the QR code says ${read}, not ${expected}`);
}
