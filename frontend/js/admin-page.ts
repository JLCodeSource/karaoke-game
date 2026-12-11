// The Admin page (admin.html): the accounts, and the buttons that fit each one.
// Everything from the server goes in as text (textContent), never as markup.
import { byId as $, make, makeButton } from "./dom.js";
import { describeError } from "./errors.js";
import { changeAccount, listAccounts, type ManagedAccount } from "./admin.js";

const ROLES = { admin: "Administrator", host: "Host", player: "Player" } as const;
const STATUSES = { active: "active", pending: "waiting for approval", disabled: "disabled" } as const;

interface Action {
  text: string;
  what: string;
  method: "POST" | "DELETE";
  /** Asked before anything is sent, for what cannot be undone. */
  ask?: string;
}

/** What can be done to this account, in the order the buttons show. */
function actionsFor({ name, role, status, second_factor }: ManagedAccount): Action[] {
  const actions: (Action | false)[] = [
    status === "pending" && { text: "Approve", what: "/approve", method: "POST" },
    status === "pending" && { text: "Refuse", what: "/refuse", method: "POST", ask: `Refuse ${name} and delete the request?` },
    status === "disabled" ? { text: "Enable", what: "/enable", method: "POST" } : { text: "Disable", what: "/disable", method: "POST" },
    role === "player" && status !== "pending" && { text: "Make host", what: "/host", method: "POST" },
    role === "host" && { text: "Remove host", what: "/host", method: "DELETE" },
    role === "admin" && { text: "Remove administrator", what: "/admin", method: "DELETE", ask: `Remove ${name}'s administrator role?` },
    { text: "Reset password", what: "/password", method: "POST", ask: `Reset ${name}'s password and sign them out?` },
    second_factor && { text: "Remove second factor", what: "/second-factor", method: "DELETE", ask: `Remove ${name}'s authenticator app and passkeys?` },
    { text: "Delete", what: "", method: "DELETE", ask: `Delete ${name} and everything of theirs? This cannot be undone.` },
  ];
  return actions.filter((a): a is Action => Boolean(a));
}

/** The new password, shown this once for the administrator to pass on. */
function showTemporary(name: string, password: string): void {
  $("temporary-name").textContent = name;
  $("temporary-password").textContent = password;
  $("temporary").hidden = false;
}

async function run(account: ManagedAccount, { what, method, ask }: Action): Promise<void> {
  if (ask && !globalThis.confirm(ask)) return;
  $("message").textContent = "";
  $("temporary").hidden = true;
  try {
    const answer = await changeAccount<{ password?: string } | null>(account.player_id, what, method);
    if (answer?.password) showTemporary(account.name, answer.password);
    await showAccounts();
  } catch (err: unknown) {
    $("message").textContent = describeError(err);
  }
}

function row(account: ManagedAccount): HTMLLIElement {
  const li = document.createElement("li");
  const seen = account.last_sign_in ? `last signed in ${new Date(account.last_sign_in).toLocaleString()}` : "never signed in";
  li.append(
    make("strong", "", account.name),
    make("p", "hint", `${ROLES[account.role]} · ${STATUSES[account.status]} · ${seen}`),
    ...actionsFor(account).map((action) => makeButton(action.text, `${action.text}: ${account.name}`, () => run(account, action))),
  );
  return li;
}

/** Fetch the accounts and draw them; anyone who is not an administrator is asked to sign in. */
export async function showAccounts(): Promise<void> {
  let accounts: ManagedAccount[] | null = null;
  try {
    accounts = await listAccounts();
  } catch (err: unknown) {
    $("message").textContent = describeError(err);
  }
  $("signed-out").hidden = accounts !== null;
  $("accounts").hidden = accounts === null;
  $("players").replaceChildren(...(accounts ?? []).map(row));
}

void showAccounts();
