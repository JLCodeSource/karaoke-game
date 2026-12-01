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
