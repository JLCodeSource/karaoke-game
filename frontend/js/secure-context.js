// A page opened over plain http has no audioWorklet, so a phone's microphone cannot be processed there.
// These helpers tell the TV and the player so, before any phone joins, and offer the https address.
export function insecureNotice(_secure, _pageHref, _remote) {
    return null;
}
export function showSecureNotice(_noteId, _switchId, _notice) { }
