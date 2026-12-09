/**
 * Design Options Studio link (FAST suite).
 * Checks the Project menu entry, env-configured URL, the explicit round-trip instructions and
 * that the launch control opens the separate local REA Spacio app in a new tab.
 */
import { test, expect } from "@playwright/test";
import { BASE, FIXTURE_PROJECT_ID } from "../helpers/env";
import { openMenuFor } from "../helpers/ui";

test("Project → Design Options opens the configured local studio in a new tab", async ({ page, context }) => {
  await context.route("http://127.0.0.1:8777/**", (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "<title>REA Spacio test stub</title>" }),
  );
  await page.goto(`${BASE}/?test=1&project=${FIXTURE_PROJECT_ID}`, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => (window as any).__mt && (window as any).__mt.loadedModelCount >= 1, null, { timeout: 90_000 });

  await openMenuFor(page, "#toggle-design-options-btn");
  await page.click("#toggle-design-options-btn");
  await expect(page.locator("#design-options-modal")).toBeVisible();
  await expect(page.locator("#design-studio-status")).toContainText(/Studio link ready/i, { timeout: 10_000 });

  const config = await (await fetch(`${BASE}/api/design-options/config`)).json();
  expect(config.enabled).toBe(true);
  expect(config.name).toBe("REA Spacio");
  expect(config.url).toBe("http://127.0.0.1:8777/");
  await expect(page.locator("#design-studio-url")).toContainText("http://127.0.0.1:8777/");
  await expect(page.locator("#open-design-studio-btn")).toHaveAttribute("href", "http://127.0.0.1:8777/");

  const [popup] = await Promise.all([
    page.waitForEvent("popup"),
    page.click("#open-design-studio-btn"),
  ]);
  await popup.waitForLoadState("domcontentloaded");
  expect(popup.url()).toBe("http://127.0.0.1:8777/");
  await expect(popup).toHaveTitle("REA Spacio test stub");
  await popup.close();

  await expect(page.locator("#design-studio-concepts-btn")).toBeVisible();
  await page.click("#design-studio-concepts-btn");
  await expect(page.locator("#design-options-modal")).toBeHidden();
  await expect(page.locator("#concepts-modal")).toBeVisible();

  await expect(page.locator("#cc-open-studio-btn")).toBeVisible();
  await page.click("#cc-open-studio-btn");
  await expect(page.locator("#concepts-modal")).toBeHidden();
  await expect(page.locator("#design-options-modal")).toBeVisible();

  await page.click("#close-design-options-btn");
  await expect(page.locator("#design-options-modal")).toBeHidden();
});
