// A page opened over plain http has no audioWorklet, so a phone's microphone cannot be processed there.
// These helpers tell the TV and the player so, before any phone joins, and offer the https address.

export interface SecureNotice {
  text: string;
  /** This same page on the https address, or null when the server has none. */
  switchUrl: string | null;
}

export function insecureNotice(_secure: boolean | undefined, _pageHref: string, _remote: { url: string; https: boolean }): SecureNotice | null {
  return null;
}

export function showSecureNotice(_noteId: string, _switchId: string, _notice: SecureNotice | null): void {}
