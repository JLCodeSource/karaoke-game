// The managing routes take the game's API key or a signed-in host's session (docs/security/hosts.md).

/** What to say when a request without a key was refused: the session is no longer a host's. */
export const HOST_SESSION_REFUSED = "Sign in again as a host, or enter the game's API key.";

/** The key header when a key was typed; none otherwise, so a host's request goes on the session cookie alone. */
export const keyHeader = (key: string | undefined): Record<string, string> => (key ? { "X-API-Key": key } : {});

/** Where the pages keep a typed key for this browser tab (sessionStorage), so the other pages can use it too. */
export const KEY_STORE = "apiKey";
