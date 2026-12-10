// The library's pointer to the first-run guide (first-run-banner-page.ts runs it on index.html).
import { byId as $ } from "./dom.js";
import { getFirstRun, needsGuide, type FirstRun } from "./first-run.js";

/** Show the pointer when the install is fresh. The server's answer decides; when it cannot answer the page stays as it was. */
export async function showBanner(): Promise<void> {
  let fresh: FirstRun;
  try {
    fresh = await getFirstRun();
  } catch {
    return;
  }
  if (!fresh.host_exists) $<HTMLAnchorElement>("manage-folders").href = "welcome.html"; // no host can manage folders yet
  if (!needsGuide(fresh)) return;
  $("first-run-text").textContent = fresh.host_exists
    ? "Your music is mounted, but no folders are chosen yet. Set up your music and choose which folders the game reads."
    : "Welcome! Set up the game: create the first host, point it at your music and add your first song.";
  $("first-run").hidden = false;
}
