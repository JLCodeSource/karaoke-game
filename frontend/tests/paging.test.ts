import { test } from "node:test";
import assert from "node:assert/strict";
import { fetchAllPages, type Page } from "../js/paging.ts";

const source = (total: number, size: number) => {
  const asked: number[] = [];
  const fetchPage = async (page: number): Promise<Page<number>> => {
    asked.push(page);
    const all = Array.from({ length: total }, (_, i) => i + 1);
    return { items: all.slice((page - 1) * size, page * size), total };
  };
  return { asked, fetchPage };
};

test("every page is read until the total is held", async () => {
  const { asked, fetchPage } = source(5, 2);
  assert.deepEqual(await fetchAllPages(fetchPage), { items: [1, 2, 3, 4, 5], total: 5 });
  assert.deepEqual(asked, [1, 2, 3]);
});

test("an empty listing takes one request", async () => {
  const { asked, fetchPage } = source(0, 2);
  assert.deepEqual(await fetchAllPages(fetchPage), { items: [], total: 0 });
  assert.deepEqual(asked, [1]);
});

test("a listing that fits one page takes one request", async () => {
  const { asked, fetchPage } = source(2, 2);
  assert.equal((await fetchAllPages(fetchPage)).items.length, 2);
  assert.deepEqual(asked, [1]);
});

test("the cap stops a listing that never ends", async () => {
  const { asked, fetchPage } = source(100, 2);
  const all = await fetchAllPages(fetchPage, 3);
  assert.deepEqual(asked, [1, 2, 3]);
  assert.equal(all.items.length, 6);
  assert.equal(all.total, 100);
});

test("a listing that shrank under us ends at the first empty page", async () => {
  const fetchPage = async (page: number): Promise<Page<number>> => ({ items: page === 1 ? [1, 2] : [], total: 9 });
  assert.deepEqual((await fetchAllPages(fetchPage)).items, [1, 2]);
});
