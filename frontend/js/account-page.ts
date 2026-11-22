// The account page (account.html): sign in or create an account, two-step codes and passkeys.
import { byId as $ } from "./dom.js";
import { describeError } from "./errors.js";
import {
  AccountError, type PasskeyInfo, addPasskey, confirmTotp, createAccount, listPasskeys, passkeysAvailable, removePasskey, removeTotp, signIn,
  signInWithPasskey, signOut, startTotp, totpState, whoAmI,
} from "./account.js";
import { claimGuestScores } from "./performances.js";

/** The browser's own "the person dismissed the passkey dialog". */
const isCancel = (err: unknown): boolean => err instanceof Error && err.name === "NotAllowedError";

async function show(): Promise<void> {
  const me = await whoAmI();
  $("signed-in").hidden = !me;
  $("form").hidden = Boolean(me);
  if (me) {
    $("me").textContent = me.name;
    const claimed = await claimGuestScores().catch(() => 0);
    if (claimed) $("claimed").textContent = `${claimed} score${claimed === 1 ? "" : "s"} you sang as a guest ${claimed === 1 ? "is" : "are"} now yours.`;
    await showTotp();
    await showPasskeys();
  }
}
async function showPasskeys(message = "", list: PasskeyInfo[] | null = null): Promise<void> {
  $("passkeys-box").hidden = !passkeysAvailable();
  if (!passkeysAvailable()) return;
  const passkeys = list ?? (await listPasskeys().catch(() => []));
  $("passkey-list").replaceChildren(
    ...passkeys.map((p) => {
      const li = document.createElement("li");
      li.textContent = `Added ${new Date(String(p["created_at"])).toLocaleDateString()} `;
      const remove = document.createElement("button");
      remove.textContent = "Remove";
      remove.onclick = async () => showPasskeys("Removed.", await removePasskey(p.id));
      li.append(remove);
      return li;
    }),
  );
  $("passkey-message").textContent = message;
}
$("passkey-add").onclick = async () => {
  try {
    const { passkeys } = await addPasskey();
    await showPasskeys("Added: next time you can sign in with it.", passkeys);
  } catch (err: unknown) {
    $("passkey-message").textContent = isCancel(err) ? "Cancelled." : describeError(err);
  }
};
$("passkey-sign-in").hidden = !passkeysAvailable();
$("passkey-sign-in").onclick = async () => {
  $("error").textContent = "";
  try {
    await signInWithPasskey();
    await show();
  } catch (err: unknown) {
    $("error").textContent = isCancel(err) ? "Cancelled." : describeError(err);
  }
};
async function showTotp(message = ""): Promise<void> {
  const state = await totpState().catch(() => "off");
  $("totp-off").hidden = state === "on";
  $("totp-on").hidden = state !== "on";
  if (state === "on") $("totp-setup").hidden = true;
  $("totp-message").textContent = message;
}
$("totp-start").onclick = async () => {
  const setup = await startTotp();
  $("totp-qr").innerHTML = String(setup["qr_svg"]); // drawn by the server from our own otpauth link
  $("totp-secret").textContent = String(setup["secret"]);
  $("totp-setup").hidden = false;
  $("totp-off").hidden = true;
};
$("totp-confirm").onclick = async () => {
  try {
    await confirmTotp($<HTMLInputElement>("totp-code").value.trim());
    $<HTMLInputElement>("totp-code").value = "";
    await showTotp("Switched on.");
  } catch (err: unknown) {
    $("totp-message").textContent = describeError(err);
  }
};
$("totp-remove").onclick = async () => {
  try {
    await removeTotp($<HTMLInputElement>("totp-off-code").value.trim());
    $<HTMLInputElement>("totp-off-code").value = "";
    await showTotp("Switched off.");
  } catch (err: unknown) {
    $("totp-message").textContent = describeError(err);
  }
};
const attempt = async (fn: (name: string, password: string) => Promise<unknown>): Promise<void> => {
  $("error").textContent = "";
  try {
    const password = $<HTMLInputElement>("password");
    await fn($<HTMLInputElement>("name").value, password.value);
    password.value = "";
    const back = new URLSearchParams(location.search).get("back");
    if (back && back.startsWith("/") && !back.startsWith("//")) location.href = back;
    else await show();
  } catch (err: unknown) {
    if (err instanceof AccountError && err.codeRequired) {
      $("code-box").hidden = false;
      $<HTMLInputElement>("code").focus();
    }
    $("error").textContent = err instanceof AccountError && err.status === 503 ? "Player accounts need the game's catalog database." : describeError(err);
  }
};
$("form").onsubmit = (event) => {
  event.preventDefault();
  const code = $<HTMLInputElement>("code").value.trim();
  void attempt((name, password) => signIn(name, password, code ? { code } : {}));
};
$("create").onclick = () => void attempt(createAccount);
$("sign-out").onclick = async () => {
  await signOut().catch(() => {});
  await show();
};
void show();
