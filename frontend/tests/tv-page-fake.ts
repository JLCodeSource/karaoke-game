// The TV page (tv.html) as its tests need it: an element for each id it declares, with the ones that start hidden.
import { installPage, type FakePage } from "./fake-dom.ts";

const IDS = ["tv-root", "tv-frame", "tv-idle", "tv-who", "tv-song", "tv-score-box", "tv-score-label", "tv-score", "tv-upnext", "tv-more", "tv-remote-link", "tv-problem", "tv-start-box", "tv-start"];

export const tvPageIds: readonly string[] = IDS;

export function installTvPage(): FakePage {
  const page = installPage(IDS, { "tv-frame": "iframe", "tv-upnext": "ol", "tv-start": "button" });
  for (const id of ["tv-frame", "tv-score-box", "tv-start-box", "tv-problem", "tv-more"]) page.el(id).hidden = true;
  return page;
}
