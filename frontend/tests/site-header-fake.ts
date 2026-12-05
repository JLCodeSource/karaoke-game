// The shared header's tests: a page with the header's who-is-signed-in slot, and /me answering as the test says.
import { installPage, setGlobal, settle, type FakePage } from "./fake-dom.ts";
import { reply } from "./helpers.ts";

/** Load the header's module on a page whose /me answers `status` with `body`. */
export async function openHeader(status: number, body: unknown): Promise<FakePage> {
  const page = installPage(["site-who"], { "site-who": "span" });
  page.el("site-who").hidden = true; // as in the markup, until someone is known to be signed in
  setGlobal("fetch", async () => reply(body, { status }));
  await import("../js/site-header.js");
  await settle(5);
  return page;
}
