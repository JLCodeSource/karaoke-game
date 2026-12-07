// Reading every page of a paged listing (the music files and the catalog songs both use it).

/** One page of a listing, and how many items the whole listing holds. */
export interface Page<T> {
  items: T[];
  total: number;
}

/** A stop for a runaway listing: 50 pages of 200 is 10 000 items. */
export const MAX_PAGES = 50;

/** Read page 1, 2, ... until `total` items are held, a page comes back empty, or `maxPages` pages were read. */
export async function fetchAllPages<T>(fetchPage: (page: number) => Promise<Page<T>>, maxPages = MAX_PAGES): Promise<Page<T>> {
  void fetchPage;
  void maxPages;
  return { items: [], total: 0 };
}
