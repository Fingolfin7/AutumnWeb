import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "@playwright/test";
import { DEMO_PASSWORD, DEMO_USERNAME } from "../e2e/constants";

/* Writes the README screenshots to docs/screenshots/. Everything shown comes
   from seed_demo plus the fictional plans, sessions, readings and timer added
   below, on the throwaway database e2e/server.mjs creates. Run it with
   screenshots/playwright.config.ts. Insights is left out: it needs an AI
   provider key, and this script adds none. */
const outDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "docs", "screenshots");

const DAY = 86_400_000;
const todayUtc = (() => {
  const now = new Date();
  return Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
})();
const isoDate = (offsetDays: number) => new Date(todayUtc + offsetDays * DAY).toISOString().slice(0, 10);
/* The weekly review covers the seven days ending yesterday (the demo profile
   is in UTC), whatever weekday it is. Times are given from that window's first day. */
const reviewStart = todayUtc - 7 * DAY;
const inReview = (day: number, hour: number) => new Date(reviewStart + day * DAY + hour * 3_600_000).toISOString();

interface Project {
  id: number;
  name: string;
}

async function seedExtras(page: Page) {
  const csrf = (await page.context().cookies()).find((c) => c.name === "csrftoken")?.value ?? "";
  const h = { "X-CSRFToken": csrf };
  const listed = (await (await page.request.get("/api/v2/projects/?limit=500")).json()) as { projects: Project[] };
  const id = (name: string) => {
    const project = listed.projects.find((p) => p.name === name);
    if (!project) throw new Error(`seed_demo has no project ${name}`);
    return project.id;
  };
  const send = async (method: "post" | "patch", url: string, data: object) => {
    const res = await page.request[method](url, { headers: h, data });
    expect(res.ok(), `${method} ${url}: ${await res.text()}`).toBeTruthy();
  };
  /** Readings before the review week, as [value, day from its first day]. */
  const earlier = async (name: string, rows: [number, number][]) => {
    for (const [value, day] of rows) await send("post", `/api/v2/projects/${id(name)}/readings/`, { value, recorded_at: inReview(day, 21) });
  };
  /** A session in the review week, logged with a reading. Evenings, clear of the seeded sessions. */
  const evening = async (name: string, day: number, minutes: number, reading: number, note: string) => {
    const start = inReview(day, 19);
    const end = new Date(Date.parse(start) + minutes * 60_000).toISOString();
    await send("post", "/api/v2/sessions/", { project_id: id(name), start, end, note, reading });
  };

  await send("patch", `/api/v2/projects/${id("Garden Planner App")}`, { due_date: isoDate(9), estimate_minutes: 900 });
  await send("patch", `/api/v2/projects/${id("Czech Language")}`, {
    due_date: isoDate(60),
    metric: { name: "Words learned", unit: "words", kind: "total", start_value: 0, target_value: 1500 },
  });
  await earlier("Czech Language", [[120, -27], [90, -20], [110, -13], [80, -6]]);
  await evening("Czech Language", 1, 45, 70, "Kitchen words and a short dialogue");
  await evening("Czech Language", 4, 60, 85, "Verbs of motion, with flashcards");

  await send("patch", `/api/v2/projects/${id("Piano Practice")}`, {
    metric: { name: "Waltz tempo", unit: "bpm", kind: "latest", start_value: 60, target_value: 120 },
  });
  await earlier("Piano Practice", [[60, -23], [66, -16], [70, -9], [74, -2]]);
  await evening("Piano Practice", 2, 40, 80, "Left hand alone, then together at 80");
  await evening("Piano Practice", 5, 50, 86, "Whole waltz at 86 without stopping");

  await send("patch", `/api/v2/projects/${id("Home Reading")}`, {
    due_date: isoDate(-2),
    metric: { name: "Pages", unit: "pages", kind: "total", start_value: 0, target_value: 420 },
  });
  await earlier("Home Reading", [[60, -18], [45, -11], [30, -4]]);
  await evening("Home Reading", 3, 55, 48, "Finished part two of the lighthouse novel");

  await send("post", "/api/v2/timers/", {
    project_id: id("Garden Planner App"),
    start: new Date(Date.now() - 47 * 60_000).toISOString(),
    note: "Watering schedule per bed",
  });
}

async function addSavedViews(page: Page) {
  await page.evaluate((since) => {
    const boot = JSON.parse(document.getElementById("autumn-bootstrap")?.textContent ?? "{}") as { user?: { id?: number } };
    const views = [
      { id: "a", name: "Czech grammar", query: "search=grammar", from: "sessions", savedAt: new Date().toISOString() },
      { id: "b", name: "Last two weeks", query: `start_date=${since}`, from: "charts", savedAt: new Date().toISOString() },
    ];
    window.localStorage.setItem(`autumn:saved-views:${boot.user?.id}`, JSON.stringify(views));
  }, isoDate(-14));
}

async function settle(page: Page) {
  await expect(page.getByRole("heading", { level: 1 }).first()).toBeAttached();
  await expect(page.locator(".error-state")).toHaveCount(0);
  await page.waitForLoadState("networkidle");
  // Charts draw after their data arrives and fonts settle.
  await page.waitForTimeout(800);
}

async function snap(page: Page, file: string, full = false) {
  // The clock column is as tall as the window, so a full page is taken in a window that tall.
  const viewport = page.viewportSize()!;
  if (full) await page.setViewportSize({ ...viewport, height: Math.max(viewport.height, await page.evaluate(() => document.documentElement.scrollHeight)) });
  await page.screenshot({ path: path.join(outDir, file), animations: "disabled" });
  await page.setViewportSize(viewport);
}

async function shoot(page: Page, url: string, file: string, full = false) {
  await page.goto(url);
  await settle(page);
  await snap(page, file, full);
}

test("capture README screenshots", async ({ page }) => {
  await page.goto("/login/");
  await page.getByLabel("Username").fill(DEMO_USERNAME);
  await page.getByLabel("Password").fill(DEMO_PASSWORD);
  await page.getByRole("button", { name: /log in/i }).click();
  await expect(page).not.toHaveURL(/\/login\//);

  await seedExtras(page);
  await addSavedViews(page);

  await shoot(page, "/", "home.png");
  await shoot(page, "/sessions/", "sessions.png");
  await shoot(page, "/timers/", "timers.png");
  await shoot(page, "/projects/", "projects.png");
  await shoot(page, "/review/weekly/", "weekly-review.png", true);

  // A merge preview only. The form is never submitted.
  await page.goto("/merge_projects/");
  await settle(page);
  await page.getByLabel("First project").selectOption({ label: "Home Reading" });
  await page.getByLabel("Second project").selectOption({ label: "Woodworking" });
  await page.getByLabel("Name for the merged project").fill("Evenings at home");
  await expect(page.locator(".merge-preview")).toContainText("session");
  await snap(page, "merge.png", true);

  for (const kind of ["rings", "heatmap", "treemap", "wordcloud"]) {
    await shoot(page, kind === "rings" ? "/charts/" : `/charts/?chart_type=${kind}`, `charts-${kind}.png`, true);
  }
  await shoot(page, "/settings/contexts/", "contexts.png");
  await shoot(page, "/settings/tags/", "tags.png");
  await shoot(page, "/settings/import/", "import.png");
  await shoot(page, "/settings/export/", "export.png");
  await shoot(page, "/settings/account/", "profile.png");
});
