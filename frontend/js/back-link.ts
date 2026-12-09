/** Where to send someone after they sign in: the page they came from, if `back` names one on this site; else null. */
export function sameSiteBack(back: string | null, origin: string): string | null {
  if (!back?.startsWith("/")) return null; // only a path: never a scheme, a host or a relative name
  let url: URL;
  try {
    url = new URL(back, origin);
  } catch {
    return null;
  }
  // "//host" and "/\host" both resolve to another host: only a link that stays on this origin is followed
  return url.origin === origin ? url.pathname + url.search + url.hash : null;
}
