/** Where to send someone after they sign in: the page they came from, if `back` names one on this site; else null. */
export function sameSiteBack(back: string | null, _origin: string): string | null {
  return back && back.startsWith("/") && !back.startsWith("//") ? back : null;
}
