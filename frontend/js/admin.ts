// The Admin page's side of the API: every account, and what an administrator does to one (docs/security/hosts.md).
import { call, type CallOptions } from "./account.js";

export interface ManagedAccount {
  player_id: string;
  name: string;
  role: "admin" | "host" | "player";
  status: "active" | "pending" | "disabled";
  second_factor: boolean;
  last_sign_in: string | null;
}

const PLAYERS = "/api/v1/admin/players";

export const listAccounts = (options?: CallOptions) =>
  call<{ players: ManagedAccount[] }>(PLAYERS, options).then((r) => r.players);

/** One change to one account: `what` is the path under the account ("" for the account itself). */
export const changeAccount = <T = null>(id: string, what: string, method: "POST" | "DELETE", options?: CallOptions) =>
  call<T>(`${PLAYERS}/${encodeURIComponent(id)}${what}`, { method, ...options });

const SETTINGS = "/api/v1/admin/settings";

export interface Settings {
  acoustid_key: { set: boolean; source: "app" | "env" | null };
  renaming: { allowed: boolean; read_only: boolean };
}

export const readSettings = (options?: CallOptions) => call<Settings>(SETTINGS, options);
export const saveAcoustidKey = (key: string, options?: CallOptions) =>
  call<null>(`${SETTINGS}/acoustid-key`, { method: "PUT", body: { key }, ...options });
export const allowRenaming = (allowed: boolean, options?: CallOptions) =>
  call<null>(`${SETTINGS}/renaming`, { method: "PUT", body: { allowed }, ...options });
export const removeAcoustidKey = (options?: CallOptions) =>
  call<null>(`${SETTINGS}/acoustid-key`, { method: "DELETE", ...options });
