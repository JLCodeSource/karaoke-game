// The shared header on the desktop pages (karaoke-frontend.13): the same places on every page (docs/design/one-app.md),
// who is signed in, and a host's mark, on the right. A guest sees no name: the Account link is where they sign in.
import { signedInAccount } from "./account.js";
import { byId, make, makeBadge } from "./dom.js";

/** Each place the header leads to, and the pages that belong to it. */
const PLACES: readonly { label: string; href: string; pages: readonly string[] }[] = [
  { label: "Library", href: "./", pages: ["", "index.html"] },
  { label: "Play", href: "tv.html", pages: ["tv.html", "player.html"] },
  { label: "Account", href: "account.html", pages: ["account.html"] },
];

/** Put the places in the page's header, marking the one this page belongs to. */
function showPlaces(): void {
  const [nav] = document.querySelectorAll("nav");
  if (!nav) return;
  const here = location.pathname.split("/").pop() ?? "";
  nav.replaceChildren(
    ...PLACES.map(({ label, href, pages }) => {
      const link = make("a", "", label);
      link.href = href;
      if (pages.includes(here)) link.setAttribute("aria-current", "page");
      return link;
    }),
  );
}

async function showWho(): Promise<void> {
  const me = await signedInAccount();
  if (!me) return;
  const who = byId("site-who");
  who.textContent = `Signed in as ${me.name}`;
  if (me.pending) who.append(makeBadge("Waiting for approval"));
  else if (me.admin) {
    const link = document.createElement("a");
    link.href = "admin.html";
    link.textContent = "Manage accounts";
    who.append(makeBadge("Admin"), link);
  } else if (me.host) who.append(makeBadge("Host"));
  who.hidden = false;
}

showPlaces();
void showWho();
