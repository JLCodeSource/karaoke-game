// Signing in on the phone page, before it joins the room: the session cookie is what names the phone's singer, so this
// comes first. A guest just starts the microphone.
import { byId as $ } from "./dom.js";
import { AccountError, createAccount, passkeysAvailable, signIn, signInWithPasskey, signOut, signedInAccount, whatWentWrong } from "./account.js";
import { claimGuestScores } from "./performances.js";
import { parseJoinHash } from "./phone.js";

const input = (id: string): HTMLInputElement => $<HTMLInputElement>(id);
const fail = (text: string): void => {
  $("sign-in-error").textContent = text;
};

/** Offer the form, or say who is signed in (whose guest scores from this phone then become theirs). */
async function show(): Promise<void> {
  const me = await signedInAccount();
  $("signed-in").hidden = !me;
  $("sign-in").hidden = Boolean(me);
  $("account").textContent = me?.name ?? "";
  if (me?.pending) fail("Your account is waiting for an administrator's approval. You can sing as a guest meanwhile.");
  else if (me?.must_change_password) fail("Choose a new password on the Account page first. You can sing as a guest meanwhile.");
  else if (me) await claimGuestScores().catch(() => 0);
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
    fail(whatWentWrong(err));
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
  fail("");
  await show();
};
// the box makes way once the phone is in the room (the page's own handlers are `onclick`, so listen beside them)
$("start-mic").addEventListener("click", () => ($("sign-in-box").hidden = true));
$("stop").addEventListener("click", () => ($("sign-in-box").hidden = false));

if (parseJoinHash(location.hash)) {
  $("passkey-sign-in").hidden = !passkeysAvailable();
  $("sign-in-box").hidden = false;
  // a name the TV preselected: only filled in, the password or passkey is still that person's to give
  input("account-name").value = new URLSearchParams(location.hash.slice(1)).get("singer") ?? "";
  void show();
}
