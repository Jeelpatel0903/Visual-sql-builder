import { expect, test } from "@playwright/test";
import { runSpSwitchScenario } from "./sp-switch-scenario.mjs";
import AxeBuilder from "@axe-core/playwright";

test("Run tab survives delayed source and execution during rapid SP switches", async ({ page }) => {
  await page.goto("/");
  await runSpSwitchScenario(page, expect);
  const accessibility = await new AxeBuilder({ page }).include('[data-testid="sp-run-panel"]').withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  expect(accessibility.violations).toEqual([]);
});
