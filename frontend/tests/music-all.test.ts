import { test } from "node:test";
import assert from "node:assert/strict";
import { listAllMusic } from "../js/music.ts";
import { reply } from "./helpers.ts";

const file = (n: number) => ({ file_id: n, path: `m/${n}.mp3`, root_path: `m/${n}.mp3`, title: `T${n}` });
const pages = (total: number, size = 2) => {
  const urls: string[] = [];
  const fetchImpl = (async (url: string) => {
    urls.push(url);
    const page = Number(new URL(url, "http://x").searchParams.get("page") ?? "1");
    const files = Array.from({ length: total }, (_, i) => file(i + 1)).slice((page - 1) * size, page * size);
    return reply({ configured: true, total, page, page_size: size, files });
  }) as typeof fetch;
  return { urls, fetchImpl };
};

test("every page of the matches is fetched, so a filter never misses files on a page it did not load", async () => {
  const { urls, fetchImpl } = pages(5);
  const all = await listAllMusic("la", { fetchImpl });
  assert.deepEqual(all.files.map((f) => f.title), ["T1", "T2", "T3", "T4", "T5"]);
  assert.equal(all.total, 5);
  assert.equal(all.configured, true);
  assert.deepEqual(urls, ["/api/v1/music/files?q=la&page_size=200", "/api/v1/music/files?q=la&page_size=200&page=2", "/api/v1/music/files?q=la&page_size=200&page=3"]);
});

test("a folder that is not set up, or a listing that fits one page, takes one request", async () => {
  const one = pages(2);
  assert.equal((await listAllMusic("", { fetchImpl: one.fetchImpl })).files.length, 2);
  assert.equal(one.urls.length, 1);
  const none = (async () => reply({ configured: false, total: 0, files: [] })) as typeof fetch;
  assert.deepEqual(await listAllMusic("", { fetchImpl: none }), { configured: false, total: 0, files: [] });
});
