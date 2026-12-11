// The account page (account.html): sign in or create an account, two-step codes and passkeys.
import { byId as $ } from "./dom.js";
import { showQr } from "./qr-svg.js";
import { describeError } from "./errors.js";
import {
  AccountError, type PasskeyInfo, addPasskey, changePassword, confirmTotp, createAccount, deleteAccount, deleteAccountWithPasskey, listPasskeys, passkeysAvailable, removePasskey, removeTotp, signIn,
  signInWithPasskey, signOut, signedInAccount, startTotp, totpState,
} from "./account.js";
import { claimGuestScores } from "./performances.js";
import { sameSiteBack } from "./back-link.js";

const input = (id: string): HTMLInputElement => $<HTMLInputElement>(id);
/** The browser's own "the person dismissed the passkey dialog". */
const isCancel = (err: unknown): boolean => err instanceof Error && err.name === "NotAllowedError";
/** What to tell the person: "Cancelled." when they dismissed the passkey dialog, otherwise the reason. */
const whatWentWrong = (err: unknown): string => (isCancel(err) ? "Cancelled." : describeError(err));

async function show(): Promise<void> {
  const me = await signedInAccount();
  $("signed-in").hidden = !me;
  $("waiting").hidden = !me?.pending;
  $("new-password-box").hidden = !me?.must_change_password;
  $("form").hidden = Boolean(me);
  if (me) {
    $("heading").textContent = "Your account";
    document.title = "Your account";
    $("me").textContent = me.name;
    // a waiting or reset account takes nothing yet: this browser's guest scores stay for later
    const claimed = me.pending || me.must_change_password ? 0 : await claimGuestScores().catch(() => 0);
    if (claimed) $("claimed").textContent = `${claimed} score${claimed === 1 ? "" : "s"} you sang as a guest ${claimed === 1 ? "is" : "are"} now yours.`;
    await showTotp();
    await showPasskeys();
  }
}
async function showPasskeys(message = "", list: PasskeyInfo[] | null = null): Promise<void> {
  $("passkeys-box").hidden = !passkeysAvailable();
  if (!passkeysAvailable()) return;
  const passkeys = list ?? (await listPasskeys().catch(() => []));
  $("delete-passkey").hidden = passkeys.length === 0;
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
    $("passkey-message").textContent = whatWentWrong(err);
  }
};
$("passkey-sign-in").hidden = !passkeysAvailable();
$("passkey-sign-in").onclick = async () => {
  $("error").textContent = "";
  try {
    await signInWithPasskey();
    await show();
  } catch (err: unknown) {
    $("error").textContent = whatWentWrong(err);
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
  showQr($("totp-qr"), setup.qr_svg);
  $("totp-secret").textContent = setup.secret;
  $("totp-setup").hidden = false;
  $("totp-off").hidden = true;
  // A phone's two-row navigation leaves the QR code running past the bottom of the screen.
  $("totp-setup").scrollIntoView({ block: "start" });
};
/** Send the code typed in box `id`; once the server takes it, empty the box and say what changed. */
async function sendCode(id: string, send: (code: string) => Promise<unknown>, done: string): Promise<void> {
  const box = input(id);
  try {
    await send(box.value.trim());
    box.value = "";
    await showTotp(done);
  } catch (err: unknown) {
    $("totp-message").textContent = describeError(err);
  }
}
$("totp-confirm").onclick = () => sendCode("totp-code", confirmTotp, "Switched on.");
$("totp-remove").onclick = () => sendCode("totp-off-code", removeTotp, "Switched off.");
const attempt = async (fn: (name: string, password: string) => Promise<unknown>): Promise<void> => {
  $("error").textContent = "";
  try {
    const password = input("password");
    await fn(input("name").value, password.value);
    password.value = "";
    const back = sameSiteBack(new URLSearchParams(location.search).get("back"), location.origin);
    if (back) location.href = back;
    else await show();
  } catch (err: unknown) {
    if (err instanceof AccountError && err.codeRequired) {
      $("code-box").hidden = false;
      input("code").focus();
    }
    $("error").textContent = err instanceof AccountError && err.status === 503 ? "Player accounts need the game's catalog database." : describeError(err);
  }
};
$("form").onsubmit = (event) => {
  event.preventDefault();
  const code = input("code").value.trim();
  void attempt((name, password) => signIn(name, password, code ? { code } : {}));
};
$("create").onclick = () => void attempt(createAccount);
$("sign-out").onclick = async () => {
  await signOut().catch(() => {});
  await show();
};

$("new-password-form").onsubmit = async (event) => {
  event.preventDefault();
  const current = input("current-password");
  const chosen = input("new-password");
  $("new-password-error").textContent = "";
  try {
    await changePassword(current.value, chosen.value);
    current.value = chosen.value = "";
    await show();
  } catch (err: unknown) {
    $("new-password-error").textContent = describeError(err);
  }
};

// --- deleting the account ---------------------------------------------------------------------------------------------
const sure = (): boolean => input("delete-sure").checked;
function closeDelete(): void {
  $("delete-confirm").hidden = true;
  $("delete-start").hidden = false;
  $("delete-code-box").hidden = true;
  for (const id of ["delete-password", "delete-code"]) input(id).value = "";
  input("delete-sure").checked = false;
  $<HTMLButtonElement>("delete-go").disabled = true;
}
async function deleted(): Promise<void> {
  closeDelete();
  $("delete-message").textContent = "";
  await show();
  $("error").textContent = "Your account and everything of yours has been deleted.";
}
async function tryDelete(proof: () => Promise<unknown>): Promise<void> {
  $("delete-message").textContent = "";
  try {
    await proof();
    await deleted();
  } catch (err: unknown) {
    if (err instanceof AccountError && err.codeRequired) {
      $("delete-code-box").hidden = false;
      input("delete-code").focus();
    }
    $("delete-message").textContent = whatWentWrong(err);
  }
}
$("delete-start").onclick = () => {
  $("delete-confirm").hidden = false;
  $("delete-start").hidden = true;
  $<HTMLButtonElement>("delete-go").disabled = !sure();
};
$("delete-cancel").onclick = closeDelete;
$("delete-sure").onchange = () => {
  $<HTMLButtonElement>("delete-go").disabled = !sure();
};
$("delete-go").onclick = async () => {
  if (!sure()) return;
  const code = input("delete-code").value.trim();
  await tryDelete(() => deleteAccount(input("delete-password").value, code ? { code } : {}));
};
$("delete-passkey").onclick = async () => {
  if (!sure()) return;
  await tryDelete(() => deleteAccountWithPasskey());
};
closeDelete(); // starts closed, whatever the markup says
void show();
