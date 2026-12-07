// axe, for the workflow tests: import { expectNoAxeProblems } from "../harness/axe.mjs".
import AxeBuilder from "@axe-core/playwright";
import { expect } from "@playwright/test";

/** axe finds nothing wrong with the page as drawn. */
export async function expectNoAxeProblems(page) {
  const found = await new AxeBuilder({ page }).analyze();
  expect(found.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`), "accessibility problems").toEqual([]);
}
