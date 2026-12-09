// The managing pages act on a signed-in host's session (an HttpOnly cookie), never on the game's API key: that key is
// for scripts and the API only (docs/security/hosts.md). A page action that needs a host, tried without one, says so.

/** What to say when a signed-in host's session was refused: it has ended. */
export const HOST_SESSION_REFUSED = "Sign in again as a host to do this.";

/** The sentence for an action that needs a host, e.g. `needHost("import songs")`. */
export const needHost = (what: string): string => `Sign in as a host to ${what}.`;

/** Say `message` in `el`, with a link to the account page where a host signs in. */
export function showNeedHost(el: HTMLElement, message: string): void {
  const link = document.createElement("a");
  link.href = "account.html";
  link.textContent = "Sign in";
  el.textContent = `${message} `;
  el.append(link);
}
