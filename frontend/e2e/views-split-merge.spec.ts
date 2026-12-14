import { expect, test, type Page, type TestInfo } from "@playwright/test";
import { toasts, trackErrors } from "./helpers";

/* Saved views, session split and the merge preview, on desktop and phone.
   Each run makes its own records, so the two projects and retries never
   share one. */
const runTag = (info: TestInfo) => `${info.project.name} ${info.retry}.${info.repeatEachIndex}`;

async function csrf(page: Page) {
  if (page.url() === "about:blank") await page.goto("/");
  return { "X-CSRFToken": (await page.context().cookies()).find((c) => c.name === "csrftoken")?.value ?? "" };
}

async function projectId(page: Page, name: string): Promise<number> {
  const listed = (await (await page.request.get("/api/v2/projects/?limit=500")).json()) as { projects: { id: number; name: string }[] };
  const project = listed.projects.find((p) => p.name === name);
  expect(project, name).toBeTruthy();
  return project!.id;
}

test("a saved view opens on Sessions and Charts", async ({ page }, testInfo) => {
  const problems = trackErrors(page);
  const name = `Grammar ${runTag(testInfo)}`;
  await page.goto("/sessions/?search=grammar");
  const views = page.getByRole("group", { name: "Saved views" });
  await views.getByRole("button", { name: "Save view" }).click();
  await views.getByLabel("Name for this view").fill(name);
  await views.getByLabel("Name for this view").press("Enter");
  await expect(toasts(page).getByText(`Saved view ${name}.`)).toBeVisible();
  await expect(views.getByRole("button", { name, exact: true })).toHaveAttribute("aria-pressed", "true");

  await page.goto("/sessions/");
  const chip = page.getByRole("group", { name: "Saved views" }).getByRole("button", { name, exact: true });
  await expect(chip).toHaveAttribute("aria-pressed", "false");
  await chip.click();
  await expect(page).toHaveURL(/[?&]search=grammar\b/);
  await expect(page.getByRole("searchbox", { name: /Search projects/ })).toHaveValue("grammar");

  await page.goto("/charts/");
  const onCharts = page.getByRole("group", { name: "Saved views" }).getByRole("button", { name, exact: true });
  await onCharts.click();
  await expect(page).toHaveURL(/[?&]search=grammar\b/);

  page.once("dialog", (dialog) => void dialog.accept());
  await page.getByRole("button", { name: `Delete saved view ${name}` }).click();
  await expect(onCharts).toHaveCount(0);
  expect(problems()).toEqual([]);
});

test("splitting a session moves its second half to another project", async ({ page }, testInfo) => {
  const problems = trackErrors(page);
  const headers = await csrf(page);
  // Far back and at a per-run hour, clear of the demo sessions and other runs.
  const day = new Date(Date.UTC(2025, 0, 10 + testInfo.retry, testInfo.project.name === "phone" ? 3 : 5));
  const created = await page.request.post("/api/v2/sessions/", {
    headers,
    data: {
      project_id: await projectId(page, "Quarterly Report"),
      start: day.toISOString(),
      end: new Date(day.getTime() + 90 * 60_000).toISOString(),
      note: `Two jobs in one ${runTag(testInfo)}`,
    },
  });
  expect(created.ok(), await created.text()).toBeTruthy();
  const { id } = (await created.json()) as { id: number };
  const target = await projectId(page, "Home Reading");

  await page.goto(`/update_session/${id}/`);
  await page.getByText("Split this session").click();
  await expect(page.getByText("45m before, 45m after")).toBeVisible();
  await page.getByLabel("Second half goes to").selectOption({ label: "Home Reading" });
  await page.getByLabel("The note stays with").selectOption("both");
  await page.getByRole("button", { name: "Split", exact: true }).click();
  await expect(toasts(page).getByText(/^Split into/)).toBeVisible();

  const first = (await (await page.request.get(`/api/v2/sessions/${id}?include=note`)).json()) as { end: string; note: string };
  expect(Date.parse(first.end)).toBe(day.getTime() + 45 * 60_000);
  await toasts(page).getByRole("button", { name: "Open the second half" }).click();
  await expect(page).not.toHaveURL(new RegExp(`/update_session/${id}/`));
  const secondId = page.url().match(/update_session\/(\d+)/)?.[1];
  const second = (await (await page.request.get(`/api/v2/sessions/${secondId}?include=note`)).json()) as { project: { id: number }; note: string };
  expect(second.project.id).toBe(target);
  expect(second.note).toBe(first.note);
  expect(problems()).toEqual([]);
});

test("the merge preview shows what moves and blocks different numbers", async ({ page }, testInfo) => {
  const problems = trackErrors(page);
  const headers = await csrf(page);
  const make = async (name: string, metric: object) => {
    const res = await page.request.post("/api/v2/projects/", { headers, data: { name } });
    expect(res.ok(), await res.text()).toBeTruthy();
    const { id } = (await res.json()) as { id: number };
    const patched = await page.request.patch(`/api/v2/projects/${id}`, { headers, data: { metric } });
    expect(patched.ok(), await patched.text()).toBeTruthy();
    return { id, name, version: ((await patched.json()) as { version: number }).version };
  };
  const pages = await make(`Pages ${runTag(testInfo)}`, { name: "Pages", unit: "pages", kind: "total", start_value: 0, target_value: 300 });
  const weight = await make(`Weight ${runTag(testInfo)}`, { name: "Weight", unit: "kg", kind: "latest", start_value: 80, target_value: 75 });

  await page.goto("/merge_projects/");
  await page.getByLabel("First project").selectOption({ label: "Home Reading" });
  await page.getByLabel("Second project").selectOption({ label: "Woodworking" });
  await page.getByLabel("Name for the merged project").fill("Never submitted");
  const preview = page.locator(".merge-preview");
  await expect(preview).toContainText(/sessions?/);
  await expect(preview).toContainText("Tags kept: creative");
  await expect(page.getByRole("button", { name: "Merge projects" })).toBeEnabled();

  await page.getByLabel("First project").selectOption({ label: pages.name });
  await page.getByLabel("Second project").selectOption({ label: weight.name });
  await expect(preview.locator(".merge-blocker").first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Merge projects" })).toBeDisabled();

  for (const project of [pages, weight]) {
    const removed = await page.request.delete(`/api/v2/projects/${project.id}`, { headers: { ...headers, "If-Match": String(project.version) } });
    expect(removed.ok(), await removed.text()).toBeTruthy();
  }
  expect(problems()).toEqual([]);
});
