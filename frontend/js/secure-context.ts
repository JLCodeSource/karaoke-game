// A page opened over plain http has no audioWorklet, so a phone's microphone cannot be processed there.
// These helpers tell the TV and the player so, before any phone joins, and offer the https address.
import { byId as $, say } from "./dom.js";

/** What the pages say (and what `startMic` throws) when the microphone cannot be processed because the page is not on https. */
export const PHONE_MIC_NEEDS_HTTPS = "Phone microphones need this page opened over HTTPS: the browser only allows audio processing on a secure page.";

const NO_HTTPS = "HTTPS is not set up on this server (turn on KARAOKE_HTTPS), so phone microphones cannot be used.";

export interface SecureNotice {
  text: string;
  /** This same page on the https address, or null when the server has none. */
  switchUrl: string | null;
}

/**
 * What to tell a page that is not a secure context (`isSecureContext` false; a browser that does not say is left
 * alone): that phone microphones need https, and where this page is on the https address the server reports.
 */
export function insecureNotice(secure: boolean | undefined, pageHref: string, remote: { url: string; https: boolean }): SecureNotice | null {
  if (secure !== false) return null;
  if (!remote.https) return { text: `${PHONE_MIC_NEEDS_HTTPS} ${NO_HTTPS}`, switchUrl: null };
  const page = new URL(pageHref);
  const secureOrigin = new URL(remote.url);
  return { text: PHONE_MIC_NEEDS_HTTPS, switchUrl: `${secureOrigin.origin}${page.pathname}${page.search}${page.hash}` };
}

/** Show the notice in `noteId` and its one-click switch in the link `switchId`; null hides both. */
export function showSecureNotice(noteId: string, switchId: string, notice: SecureNotice | null): void {
  say(noteId, notice?.text ?? null);
  const link = $<HTMLAnchorElement>(switchId);
  link.hidden = notice?.switchUrl == null;
  if (notice?.switchUrl != null) {
    link.href = notice.switchUrl;
    link.textContent = "Switch to the secure address";
  }
}
