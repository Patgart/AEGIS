import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.route("**/api/v1/session", (route) => route.fulfill({ status: 401 }));
});

test("keyboard reaches visibly focused skip link, theme and main landmark", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  const skipLink = page.getByRole("link", { name: "Skip to main content" });
  const theme = page.getByRole("combobox", { name: "Theme" });

  await page.keyboard.press("Tab");
  await expect(skipLink).toBeFocused();
  await expect(skipLink).toHaveCSS("clip-path", "none");
  await expect(skipLink).toHaveCSS("outline-style", "solid");
  await page.keyboard.press("Tab");
  await expect(theme).toBeFocused();
  await expect(theme).toHaveCSS("outline-style", "solid");
  await page.keyboard.press("ArrowDown");
  await expect(theme).toHaveValue("light");
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  await expect(page.getByRole("banner")).toBeVisible();
  await expect(page.getByRole("contentinfo")).toBeVisible();
});

test("explicit theme survives reload and System respects the OS setting", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "light" });
  await page.goto("/");
  const theme = page.getByRole("combobox", { name: "Theme" });
  const app = page.locator(".app");
  await theme.selectOption("dark");
  await expect(app).toHaveCSS("color-scheme", "dark");
  await page.reload();
  await expect(theme).toHaveValue("dark");
  await expect(app).toHaveCSS("color-scheme", "dark");
  await theme.selectOption("system");
  await expect(app).toHaveCSS("color-scheme", "light");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(app).toHaveCSS("color-scheme", "dark");
  await page.reload();
  await expect(theme).toHaveValue("system");
});

for (const width of [360, 1440]) {
  test(`shell fits the ${width}px viewport without horizontal scrolling`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Security workspace" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}
