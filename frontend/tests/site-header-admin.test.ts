// An administrator gets a link to the Admin page beside their name (karaoke-admin-role).
import { test } from "node:test";
import assert from "node:assert/strict";
import { openHeader } from "./site-header-fake.ts";

const page = await openHeader(200, { player_id: "p3", name: "Root", host: true, admin: true });

test("an administrator is badged Admin and linked to the Admin page", () => {
  const [badge, link] = page.el("site-who").children;
  assert.equal(badge?.textContent, "Admin");
  assert.equal(link?.textContent, "Manage accounts");
  assert.equal(link?.href, "admin.html");
});
