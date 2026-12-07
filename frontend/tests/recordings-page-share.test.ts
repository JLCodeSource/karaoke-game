// Sharing a recording from the recordings page: make a private link (optionally expiring), see the links, revoke
// one (karaoke-video-share-link).
import { test } from "node:test";
import assert from "node:assert/strict";
import { settle, type FakeElement } from "./fake-dom.ts";
import { aRecording } from "./helpers.ts";
import { SHARE_TOKEN, openRecordingsPage } from "./recordings-page-fake.ts";

const opened = await openRecordingsPage({ recordings: [aRecording({ recording_id: "v1", kind: "video" })] });
const row = (): FakeElement => {
  const first = opened.page.el("recording-list").children[0];
  if (!first) throw new Error("no row");
  return first;
};
const find = (selector: string): FakeElement => {
  const found = row().querySelector(selector);
  if (!found) throw new Error(`no ${selector} in the row`);
  return found;
};
const click = async (selector: string): Promise<void> => {
  await find(selector).fire("click");
  await settle();
};

test("sharing starts closed: one Share button, and nothing asked of the server", () => {
  assert.equal(find("div.share-panel").hidden, true);
  assert.ok(!opened.sent.some((s) => s.includes("/shares")));
});

test("Share opens the panel and lists the recording's links (none yet)", async () => {
  await click("button.share");
  assert.equal(find("div.share-panel").hidden, false);
  assert.ok(opened.sent.includes("GET /api/v1/recordings/v1/shares"));
  assert.equal(find("ul.links").children.length, 0);
  assert.match(find("p.no-links").textContent, /No links yet/);
});

test("a link that expires in 7 days is made, shown in full once, and listed with its expiry", async () => {
  const expiry = find("select.expiry");
  for (const value of ["", "1", "7", "30"]) assert.ok(expiry.options.some((o) => o.value === value), value);
  expiry.value = "7";
  await click("button.make-link");
  assert.ok(opened.sent.includes("POST /api/v1/recordings/v1/shares"));
  assert.deepEqual(opened.bodies.at(-1), { expires_in_days: 7 });
  assert.equal(find("input.link").value, `https://game.test/watch.html#${SHARE_TOKEN}`);
  assert.equal(find("input.link").attributes["readonly"], "");
  const links = find("ul.links").children;
  assert.equal(links.length, 1);
  assert.match(links[0]?.textContent ?? "", /expires/i);
  assert.equal(find("p.no-links").hidden, true);
});

test("a link with no expiry sends null and is listed as never expiring", async () => {
  find("select.expiry").value = "";
  await click("button.make-link");
  assert.deepEqual(opened.bodies.at(-1), { expires_in_days: null });
  assert.match(find("ul.links").children.map((li) => li.textContent).join("|"), /until revoked/i);
});

test("Revoke removes that link on the server and from the list", async () => {
  const first = find("ul.links").children[0];
  await first?.querySelector("button.revoke")?.fire("click");
  await settle();
  assert.ok(opened.sent.includes("DELETE /api/v1/shares/s1"));
  assert.deepEqual(opened.shares.map((s) => s.share_id), ["s2"]);
  assert.equal(find("ul.links").children.length, 1);
});
