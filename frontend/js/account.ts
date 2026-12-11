// Player accounts from the page's side: who is signed in, create an account, sign in and out.

import { describeError } from "./errors.js";
import { defaultFetch } from "./http.js";

export interface Player {
  player_id: string;
  name: string;
  /** This session has host powers: the managing pages work without the API key. */
  host?: boolean;
  /** An administrator: the Admin page is theirs. */
  admin?: boolean;
  /** A new account an administrator has not approved yet. */
  pending?: boolean;
  /** The password was reset: it has to be changed before anything is kept under the account. */
  must_change_password?: boolean;
}

/** Every call takes these; tests pass their own fetch. */
export interface CallOptions {
  fetchImpl?: typeof fetch;
}

/** What went wrong with a request: the server's message, its HTTP status, and whether a 2FA code is needed. */
export class AccountError extends Error {
  status = 0;
  codeRequired = false;
}

/** What to tell the person: "Cancelled." when they dismissed the browser's passkey dialog, otherwise the reason. */
export const whatWentWrong = (err: unknown): string => (err instanceof Error && err.name === "NotAllowedError" ? "Cancelled." : describeError(err));

/** The part of a registered credential the page reports (a list entry on the account page). */
export interface PasskeyInfo {
  id: string;
  [field: string]: unknown;
}

/** What the server's `detail` can be: its own sentence, a message with a code flag, or FastAPI's list of field errors. */
type Detail = string | { message?: string; code_required?: boolean } | { loc?: unknown[]; msg?: string }[];

/** The detail in words, or null when it holds none. A field error names its field: "name: String should have ...". */
function detailMessage(detail: Detail | undefined): string | null {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const fields = detail.flatMap((e) => (e.msg ? [`${String(e.loc?.at(-1) ?? "")}: ${e.msg}`.replace(/^: /, "")] : []));
    return fields.length ? fields.join("; ") : null;
  }
  return detail?.message ?? null;
}

export async function call<T = unknown>(
  path: string,
  { method = "GET", body, fetchImpl = defaultFetch }: { method?: string; body?: unknown } & CallOptions = {},
): Promise<T> {
  const res = await fetchImpl(path, {
    method,
    credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 204) return null as T;
  const json = (await res.json().catch(() => ({}))) as { detail?: Detail };
  if (!res.ok) {
    const detail = json.detail;
    const err = new AccountError(detailMessage(detail) ?? `Request failed (${res.status})`);
    err.status = res.status;
    err.codeRequired = typeof detail === "object" && !Array.isArray(detail) && Boolean(detail?.code_required);
    throw err;
  }
  return json as T;
}

/**
 * The signed-in player ({ player_id, name }), or null (also when accounts are not available). A waiting or reset
 * account is null too: the server keeps nothing for it yet, so the pages treat its browser as a guest's.
 */
export async function whoAmI(options?: CallOptions): Promise<Player | null> {
  const me = await signedInAccount(options);
  return me?.pending || me?.must_change_password ? null : me;
}

/** The signed-in account, waiting ones included (the account page and the header say what it is waiting for). */
export async function signedInAccount(options?: CallOptions): Promise<Player | null> {
  try {
    return await call<Player>("/api/v1/me", options);
  } catch {
    return null;
  }
}

/** Whether this session has host powers (a host signed in with the authenticator code or a passkey). */
export async function isHost(options?: CallOptions): Promise<boolean> {
  return (await whoAmI(options))?.host === true;
}

/** A request body with the authenticator app's code added, when there is one. */
const withCode = (body: Record<string, string>, code: string | undefined) => (code ? { ...body, code } : body);

export const createAccount = (name: string, password: string, options?: CallOptions) => call<Player>("/api/v1/players", { method: "POST", body: { name, password }, ...options });
/** Sign in; `code` is the authenticator app's code, when the player has one (an error with codeRequired asks). */
export const signIn = (name: string, password: string, options: CallOptions & { code?: string } = {}) => {
  const { code, ...rest } = options;
  return call<Player>("/api/v1/sessions", { method: "POST", body: withCode({ name, password }, code), ...rest });
};
export const signOut = (options?: CallOptions) => call<null>("/api/v1/sessions", { method: "DELETE", ...options });

/** Choose a new password, proving the current one. */
export const changePassword = (current: string, password: string, options?: CallOptions) =>
  call<null>("/api/v1/me/password", { method: "POST", body: { current_password: current, password }, ...options });

export const totpState = (options?: CallOptions) => call<{ state: string }>("/api/v1/me/totp", options).then((r) => r.state);
/** What the server sends to set up an authenticator app: the key to type, the otpauth link and the QR drawn from it. */
export interface TotpSetup { secret: string; uri: string; qr_svg: string }
export const startTotp = (options?: CallOptions) => call<TotpSetup>("/api/v1/me/totp", { method: "POST", ...options });
export const confirmTotp = (code: string, options?: CallOptions) => call<unknown>("/api/v1/me/totp/confirm", { method: "POST", body: { code }, ...options });
export const removeTotp = (code: string, options?: CallOptions) => call<unknown>("/api/v1/me/totp/remove", { method: "POST", body: { code }, ...options });

// --- passkeys -----------------------------------------------------------------------------------------------------
// The server sends WebAuthn options as JSON with base64url strings; the browser API wants ArrayBuffers, and its
// answer has to go back as JSON again.

export function fromBase64url(text: string): ArrayBuffer {
  const padded = text.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((text.length + 3) % 4);
  return Uint8Array.from(atob(padded), (c) => c.charCodeAt(0)).buffer;
}

export function toBase64url(buffer: ArrayBuffer): string {
  let text = "";
  for (const byte of new Uint8Array(buffer)) text += String.fromCharCode(byte);
  return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Creation options from the server, ready for navigator.credentials.create({ publicKey }). */
export function creationOptions(json: PublicKeyCredentialCreationOptionsJSON): PublicKeyCredentialCreationOptions {
  const { extensions: _ignored, ...rest } = json; // the browser fills client extension inputs itself
  return {
    ...rest,
    challenge: fromBase64url(json.challenge),
    user: { ...json.user, id: fromBase64url(json.user.id) },
    excludeCredentials: (json.excludeCredentials ?? []).map((c) => ({ ...c, id: fromBase64url(c.id) })) as PublicKeyCredentialDescriptor[],
  } as PublicKeyCredentialCreationOptions;
}

/** Request options from the server, ready for navigator.credentials.get({ publicKey }). */
export function requestOptions(json: PublicKeyCredentialRequestOptionsJSON): PublicKeyCredentialRequestOptions {
  const { extensions: _ignored, ...rest } = json;
  return {
    ...rest,
    challenge: fromBase64url(json.challenge),
    allowCredentials: (json.allowCredentials ?? []).map((c) => ({ ...c, id: fromBase64url(c.id) })) as PublicKeyCredentialDescriptor[],
  } as PublicKeyCredentialRequestOptions;
}

/** A PublicKeyCredential as JSON the server understands. */
export interface CredentialJson {
  id: string;
  rawId: string;
  type: string;
  response: {
    clientDataJSON: string;
    attestationObject?: string;
    transports?: string[];
    authenticatorData?: string;
    signature?: string;
    userHandle?: string;
  };
  clientExtensionResults: Record<string, never>;
}

export function credentialJson(credential: PublicKeyCredential): CredentialJson {
  const r = credential.response as AuthenticatorResponse &
    Partial<{ attestationObject: ArrayBuffer; authenticatorData: ArrayBuffer; signature: ArrayBuffer; userHandle: ArrayBuffer | null; getTransports(): string[] }>;
  const response: CredentialJson["response"] = { clientDataJSON: toBase64url(r.clientDataJSON) };
  if (r.attestationObject) {
    response.attestationObject = toBase64url(r.attestationObject);
    response.transports = r.getTransports?.() ?? [];
  }
  if (r.authenticatorData) response.authenticatorData = toBase64url(r.authenticatorData);
  if (r.signature) response.signature = toBase64url(r.signature);
  if (r.userHandle) response.userHandle = toBase64url(r.userHandle);
  return { id: credential.id, rawId: toBase64url(credential.rawId), type: credential.type, response, clientExtensionResults: {} };
}

export const passkeysAvailable = () => Boolean(globalThis.PublicKeyCredential) && globalThis.isSecureContext;

/** Add a passkey for the signed-in player (the device asks for a fingerprint, face or PIN). */
export async function addPasskey({ credentials = globalThis.navigator?.credentials, ...options }: CallOptions & { credentials?: CredentialsContainer } = {}) {
  const json = await call<PublicKeyCredentialCreationOptionsJSON>("/api/v1/me/passkeys/options", { method: "POST", ...options });
  const credential = await credentials?.create({ publicKey: creationOptions(json) });
  if (!credential) throw new AccountError("This browser cannot create a passkey.");
  return call<{ passkeys: PasskeyInfo[] }>("/api/v1/me/passkeys", { method: "POST", body: { credential: credentialJson(credential as PublicKeyCredential) }, ...options });
}

/** Fetch the server's request options from `path`, have the device answer them, and return the answer as JSON. */
async function answerChallenge(path: string, credentials: CredentialsContainer | undefined, options: CallOptions, cannot: string): Promise<CredentialJson> {
  const json = await call<PublicKeyCredentialRequestOptionsJSON>(path, { method: "POST", ...options });
  const credential = await credentials?.get({ publicKey: requestOptions(json) });
  if (!credential) throw new AccountError(cannot);
  return credentialJson(credential as PublicKeyCredential);
}

/** Sign in with a passkey on this device; no name needed. */
export async function signInWithPasskey({ credentials = globalThis.navigator?.credentials, ...options }: CallOptions & { credentials?: CredentialsContainer } = {}) {
  const credential = await answerChallenge("/api/v1/passkeys/options", credentials, options, "This browser cannot sign in with a passkey.");
  return call<Player>("/api/v1/passkeys/sign-in", { method: "POST", body: { credential }, ...options });
}

export const listPasskeys = (options?: CallOptions) => call<{ passkeys: PasskeyInfo[] }>("/api/v1/me/passkeys", options).then((r) => r.passkeys);
export const removePasskey = (id: string, options?: CallOptions) =>
  call<{ passkeys: PasskeyInfo[] }>(`/api/v1/me/passkeys/${encodeURIComponent(id)}/remove`, { method: "POST", ...options }).then((r) => r.passkeys);

// --- deleting the account -----------------------------------------------------------------------------------------

/** Delete the account and all its data, proving it with the password (and the app's code, when the player has one). */
export const deleteAccount = (password: string, options: CallOptions & { code?: string } = {}) => {
  const { code, ...rest } = options;
  return call<null>("/api/v1/me", { method: "DELETE", body: withCode({ password }, code), ...rest });
};

/** Delete the account and all its data, proving it with one of the player's passkeys. */
export async function deleteAccountWithPasskey({ credentials = globalThis.navigator?.credentials, ...options }: CallOptions & { credentials?: CredentialsContainer } = {}) {
  const credential = await answerChallenge("/api/v1/me/delete/options", credentials, options, "This browser cannot confirm with a passkey.");
  return call<null>("/api/v1/me/delete/passkey", { method: "POST", body: { credential }, ...options });
}
