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
