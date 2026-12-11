// Sign-up approval, end to end (karaoke-admin-role): a new account waits, an administrator approves it on the Admin
// page, and it is let in. Run by scripts/test-changed.sh on its own, with the app restarted with SIGN_UP=approval and
// the stack's host made an administrator.
import { randomBytes } from "node:crypto";
import { test, expect, SIGNED_OUT } from "../harness/fixtures.mjs";

test.skip(process.env.E2E_SIGN_UP !== "approval", "needs the stack restarted with SIGN_UP=approval");

test("an administrator approves a pending sign-up", async ({ open, seed }) => {
  const name = `Newcomer ${randomBytes(3).toString("hex")}`;
  const { page: newcomer } = await open("phone", { allow: SIGNED_OUT });
  await newcomer.goto("/account.html");
  await newcomer.locator("#name").fill(name);
  await newcomer.locator("#password").fill(randomBytes(12).toString("hex"));
  await newcomer.locator("#create").click();
  await expect(newcomer.locator("#waiting")).toBeVisible();

  const { context, page: admin } = await open("host");
  await seed.host(context);
  await admin.goto("/admin.html");
  const row = admin.locator("#players li", { hasText: name });
  await expect(row).toContainText("waiting for approval");
  await row.getByRole("button", { name: `Approve: ${name}` }).click();
  await expect(row).toContainText("active");

  await newcomer.reload();
  await expect(newcomer.locator("#signed-in")).toBeVisible();
  await expect(newcomer.locator("#waiting")).toBeHidden();
});
