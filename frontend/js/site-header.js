// The shared header on the desktop pages (karaoke-frontend.13): names who is signed in, and marks a host, on the right.
// A guest sees nothing there: the header's Account link is where they sign in.
import { signedInAccount } from "./account.js";
import { byId, makeBadge } from "./dom.js";
async function showWho() {
    const me = await signedInAccount();
    if (!me)
        return;
    const who = byId("site-who");
    who.textContent = `Signed in as ${me.name}`;
    if (me.pending)
        who.append(makeBadge("Waiting for approval"));
    else if (me.admin) {
        const link = document.createElement("a");
        link.href = "admin.html";
        link.textContent = "Manage accounts";
        who.append(makeBadge("Admin"), link);
    }
    else if (me.host)
        who.append(makeBadge("Host"));
    who.hidden = false;
}
void showWho();
