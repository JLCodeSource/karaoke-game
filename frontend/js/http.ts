// The fetch the API wrappers use unless a test hands them its own: looked up at call time, so a page test can replace
// the global one after the module has loaded.

export const defaultFetch: typeof fetch = (input, init) => fetch(input, init);

/** A same-origin JSON POST, with the cookie. */
export const postJson = (fetchImpl: typeof fetch, url: string, body: object): Promise<Response> =>
  fetchImpl(url, { method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
