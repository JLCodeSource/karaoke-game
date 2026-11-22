// Looking up the page's elements by id, with the type the page promises (a missing one is a bug in the page: it throws).

export function byId<T extends HTMLElement = HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`The page has no element #${id}`);
  return el as T;
}
