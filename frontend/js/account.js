// Player accounts from the page's side: who is signed in, create an account, sign in and out.

async function call(path, { method = "GET", body, fetchImpl = (...a) => fetch(...a) } = {}) {
  const res = await fetchImpl(path, {
    method,
    credentials: "same-origin",
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 204) return null;
  const json = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = json.detail;
    const message = typeof detail === "string" ? detail : detail?.message ?? `Request failed (${res.status})`;
    const err = new Error(message);
    err.status = res.status;
    err.codeRequired = Boolean(detail?.code_required);
    throw err;
  }
  return json;
}

/** The signed-in player ({ player_id, name }), or null (also when accounts are not available). */
export async function whoAmI(options) {
  try {
    return await call("/api/v1/me", options);
  } catch {
    return null;
  }
}

export const createAccount = (name, password, options) => call("/api/v1/players", { method: "POST", body: { name, password }, ...options });
/** Sign in; `code` is the authenticator app's code, when the player has one (an error with codeRequired asks). */
export const signIn = (name, password, options = {}) => {
  const { code, ...rest } = options;
  return call("/api/v1/sessions", { method: "POST", body: code ? { name, password, code } : { name, password }, ...rest });
};
export const signOut = (options) => call("/api/v1/sessions", { method: "DELETE", ...options });

export const totpState = (options) => call("/api/v1/me/totp", options).then((r) => r.state);
export const startTotp = (options) => call("/api/v1/me/totp", { method: "POST", ...options });
export const confirmTotp = (code, options) => call("/api/v1/me/totp/confirm", { method: "POST", body: { code }, ...options });
export const removeTotp = (code, options) => call("/api/v1/me/totp/remove", { method: "POST", body: { code }, ...options });

// --- passkeys -----------------------------------------------------------------------------------------------------
// The server sends WebAuthn options as JSON with base64url strings; the browser API wants ArrayBuffers, and its
// answer has to go back as JSON again.

export function fromBase64url(text) {
  const padded = text.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((text.length + 3) % 4);
  return Uint8Array.from(atob(padded), (c) => c.charCodeAt(0)).buffer;
}

export function toBase64url(buffer) {
  let text = "";
  for (const byte of new Uint8Array(buffer)) text += String.fromCharCode(byte);
  return btoa(text).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** Creation options from the server, ready for navigator.credentials.create({ publicKey }). */
export function creationOptions(json) {
  return {
    ...json,
    challenge: fromBase64url(json.challenge),
    user: { ...json.user, id: fromBase64url(json.user.id) },
    excludeCredentials: (json.excludeCredentials ?? []).map((c) => ({ ...c, id: fromBase64url(c.id) })),
  };
}

/** Request options from the server, ready for navigator.credentials.get({ publicKey }). */
export function requestOptions(json) {
  return {
    ...json,
    challenge: fromBase64url(json.challenge),
    allowCredentials: (json.allowCredentials ?? []).map((c) => ({ ...c, id: fromBase64url(c.id) })),
  };
}

/** A PublicKeyCredential as JSON the server understands. */
export function credentialJson(credential) {
  const r = credential.response;
  const response = { clientDataJSON: toBase64url(r.clientDataJSON) };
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
export async function addPasskey({ credentials = globalThis.navigator?.credentials, ...options } = {}) {
  const json = await call("/api/v1/me/passkeys/options", { method: "POST", ...options });
  const credential = await credentials.create({ publicKey: creationOptions(json) });
  return call("/api/v1/me/passkeys", { method: "POST", body: { credential: credentialJson(credential) }, ...options });
}

/** Sign in with a passkey on this device; no name needed. */
export async function signInWithPasskey({ credentials = globalThis.navigator?.credentials, ...options } = {}) {
  const json = await call("/api/v1/passkeys/options", { method: "POST", ...options });
  const credential = await credentials.get({ publicKey: requestOptions(json) });
  return call("/api/v1/passkeys/sign-in", { method: "POST", body: { credential: credentialJson(credential) }, ...options });
}

export const listPasskeys = (options) => call("/api/v1/me/passkeys", options).then((r) => r.passkeys);
export const removePasskey = (id, options) =>
  call(`/api/v1/me/passkeys/${encodeURIComponent(id)}/remove`, { method: "POST", ...options }).then((r) => r.passkeys);
