// Signing in on the phone page, before it joins the room: the session cookie is what names the phone's singer, so this
// comes first. A guest just starts the microphone.
import { byId as $ } from "./dom.js";
import { describeError } from "./errors.js";
import { AccountError, createAccount, passkeysAvailable, signIn, signInWithPasskey, signOut, whoAmI } from "./account.js";
import { claimGuestScores } from "./performances.js";
import { parseJoinHash } from "./phone.js";

const input = (id: string): HTMLInputElement => $<HTMLInputElement>(id);
const fail = (text: string): void => {
  $("sign-in-error").textContent = text;
};

/** Offer the form, or say who is signed in (whose guest scores from this phone then become theirs). */
async function show(): Promise<void> {
  const me = await whoAmI();
  $("signed-in").hidden = !me;
  $("sign-in").hidden = Boolean(me);
  $("account").textContent = me?.name ?? "";
  if (me) await claimGuestScores().catch(() => 0);
}

async function attempt(enter: () => Promise<unknown>): Promise<void> {
  fail("");
  try {
    await enter();
    input("account-password").value = "";
    input("account-code").value = "";
    $("account-code-box").hidden = true;
    await show();
  } catch (err: unknown) {
    if (err instanceof AccountError && err.codeRequired) $("account-code-box").hidden = false;
    // the browser's own "the person dismissed the passkey dialog"
    fail(err instanceof Error && err.name === "NotAllowedError" ? "Cancelled." : describeError(err));
  }
}

const name = (): string => input("account-name").value;
const password = (): string => input("account-password").value;
$("sign-in").onsubmit = (event) => {
  event.preventDefault();
  const code = input("account-code").value.trim();
  void attempt(() => signIn(name(), password(), code ? { code } : {}));
};
$("create").onclick = () => attempt(() => createAccount(name(), password()));
$("passkey-sign-in").onclick = () => attempt(() => signInWithPasskey());
$("sign-out").onclick = async () => {
  await signOut().catch(() => {});
  await show();
};
// the box makes way once the phone is in the room (the page's own handlers are `onclick`, so listen beside them)
$("start-mic").addEventListener("click", () => ($("sign-in-box").hidden = true));
$("stop").addEventListener("click", () => ($("sign-in-box").hidden = false));

if (parseJoinHash(location.hash)) {
  $("passkey-sign-in").hidden = !passkeysAvailable();
  $("sign-in-box").hidden = false;
  void show();
}
