import { expect, test } from "@playwright/test";

test("the entire navigation pill is clickable after scrolling", async ({ page, isMobile }) => {
  await page.goto("/sessions/");
  await expect(page.locator(".session-project").first()).toBeVisible();
  const nav = page.getByRole("navigation", { name: "Primary" });
  for (const width of isMobile ? [390] : [1000, 1280, 1817]) {
    await page.setViewportSize({ width, height: 800 });
    await page.evaluate(() => window.scrollTo(0, 900));
    expect(await page.evaluate(() => window.scrollY)).toBeGreaterThan(100);
    const blocked = await nav.locator(".tab:visible").evaluateAll((tabs) => tabs.flatMap((tab) => {
      const { x, y, width, height } = tab.getBoundingClientRect();
      const hit = document.elementFromPoint(x + width / 2, y + height / 2);
      return tab.contains(hit) ? [] : [tab.textContent + " covered by " + hit?.className];
    }));
    expect.soft(blocked, String(width)).toEqual([]);
  }
  await nav.getByRole("button", { name: "More" }).click();
  await expect(page.getByRole("dialog").getByRole("link", { name: "Settings" })).toBeVisible();
  await page.keyboard.press("Escape");
  await nav.getByRole("link", { name: "Projects" }).click();
  await expect(page).toHaveURL(/\/projects\/$/);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(0);
});

test("Back reopens the filtered list where I left it", async ({ page }) => {
  await page.goto("/sessions/?search=Piano");
  const row = page.getByRole("region", { name: "Sessions" }).getByRole("listitem").last();
  await expect(row).toContainText("Piano Practice");
  await row.hover();
  await row.getByRole("button", { name: "Session actions" }).click();
  const y = await page.evaluate(() => window.scrollY);
  expect(y).toBeGreaterThan(100);
  await page.getByRole("dialog", { name: "Session actions" }).getByRole("link", { name: "Edit session" }).click();
  const back = page.getByRole("link", { name: "Back", exact: true });
  await expect(back).toBeVisible();
  expect.soft(await page.evaluate(() => window.scrollY)).toBe(0);
  await back.click();
  await expect(page).toHaveURL(/\/sessions\/\?search=Piano$/);
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(y);
  await page.goForward();
  await expect(page).toHaveURL(/\/update_session\//);
  await page.goBack();
  await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(y);
});

test("the top shortcut clears the document scroll without changing pages", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/sessions/");
  await expect(page.locator(".session-project").first()).toBeVisible();
  const top = page.getByRole("button", { name: "Back to top" });
  await expect(top).toBeHidden();
  await page.evaluate(() => window.scrollTo(0, window.innerHeight + 50));
  await expect(top).toBeVisible();
  await top.click();
  await expect(top).toBeHidden();
  await expect(page.getByRole("main")).toBeFocused();
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  await expect(page).toHaveURL(/\/sessions\/$/);
});

test("a direct visit has an in-app fallback, and switching modes preserves Back", async ({ page }) => {
  await page.goto("/sessions/");
  await page.goto("/start_timer/");
  const back = page.getByRole("link", { name: "Back", exact: true });
  await back.click();
  await expect(page).toHaveURL(/\/timers\/$/);
  await page.getByRole("link", { name: "New timer" }).click();
  await page.getByRole("tab", { name: "Log past" }).click();
  await back.click();
  await expect(page).toHaveURL(/\/timers\/$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/sessions\/$/);
});

test("nested Back links return through the project to the original search", async ({ page }) => {
  const back = page.getByRole("link", { name: "Back", exact: true });
  await page.goto("/sessions/?search=Piano");
  await page.locator(".session-project").first().click();
  await expect(page).toHaveURL(/\/update_project\//);
  await page.getByRole("link", { name: "New subproject", exact: true }).click();
  await back.click();
  await expect(page).toHaveURL(/\/update_project\//);
  await back.click();
  await expect(page).toHaveURL(/\/sessions\/\?search=Piano$/);
});
