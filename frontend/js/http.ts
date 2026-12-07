// The fetch the API wrappers use unless a test hands them its own: looked up at call time, so a page test can replace
// the global one after the module has loaded.

export const defaultFetch: typeof fetch = (input, init) => fetch(input, init);
