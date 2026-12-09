/**
 * Q2 grouped toolbar: most commands live in View / Data / Project / user menus.
 * openMenuFor() opens the menu that contains a control (no-op if the control is already visible).
 */
import { expect, type Page } from "@playwright/test";

export async function openMenuFor(page: Page, selector: string): Promise<void> {
  const el = page.locator(selector).first();
  if (await el.isVisible()) return;
  const menu = await el.evaluate((n) => n.closest(".menu")?.getAttribute("data-menu") ?? null);
  if (menu) {
    await page.locator(`[data-menu-trigger="${menu}"]`).click();
  }
  await expect(el).toBeVisible();
}

/** Click a toolbar command wherever it lives. */
export async function clickToolbar(page: Page, selector: string): Promise<void> {
  await openMenuFor(page, selector);
  await page.locator(selector).first().click();
}
