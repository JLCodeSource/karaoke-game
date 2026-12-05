// The shared header on the desktop pages (karaoke-frontend.13): names who is signed in, and marks a host, on the right.
// A guest sees nothing there: the header's Account link is where they sign in.
import { whoAmI } from "./account.js";
import { byId } from "./dom.js";
async function showWho() {
    const me = await whoAmI();
    if (!me)
        return;
    const who = byId("site-who");
    who.textContent = `Signed in as ${me.name}`;
    if (me.host) {
        const badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = "Host";
        who.append(badge);
    }
    who.hidden = false;
}
void showWho();
