import { expect, test } from "@playwright/test";
import { trackErrors } from "./helpers";

test("Home opens on an earlier year's entry and can turn to another", async ({ page }, info) => {
  const problems = trackErrors(page);
  await page.goto("/");
  const csrf = (await page.context().cookies()).find((cookie) => cookie.name === "csrftoken")!.value;
  const headers = { "X-CSRFToken": csrf };
  // The account's own date, whatever zone this machine is in.
  const { date } = await (await page.request.get("/api/v2/on-this-day/")).json();
  // 2004 and 2008 have a 29 February too; the phone run gets its own years.
  const [older, newer] = info.project.name === "phone" ? [1996, 2000] : [2004, 2008];
  const { projects } = await (await page.request.get("/api/v2/projects/")).json();
  const ids: number[] = [];
  const add = async (year: number, hour: number, note: string) => {
    const day = `${year}${date.slice(4)}T${hour}`;
    const response = await page.request.post("/api/v2/sessions/", {
      headers, data: { project_id: projects[0].id, start: `${day}:00:00Z`, end: `${day}:30:00Z`, note },
    });
    expect(response.ok(), await response.text()).toBeTruthy();
    ids.push((await response.json()).id);
  };
  const long = `Levelled the ${older} shelves. ${"Shimmed the left bracket and tried again. ".repeat(30)}`;
  try {
    await add(older, 10, long);
    await add(older, 12, "Swept up.");
    await add(newer, 10, `Ordered twine in ${newer}.`);
    await page.reload();
    const card = page.locator("section", { has: page.getByRole("button", { name: /On this day/ }) });
    await card.getByRole("button", { name: String(older), exact: true }).click();
    await expect(card.getByText(`Levelled the ${older} shelves.`)).toBeVisible();
    await expect(card.getByText("Swept up.")).toHaveCount(0);
    await card.getByRole("button", { name: "Read the whole day" }).click();
    await expect(card.getByText("Swept up.")).toBeVisible();
    await card.getByRole("button", { name: "Show less" }).click();
    await expect(card.getByText("Swept up.")).toHaveCount(0);
    await card.getByRole("button", { name: String(newer), exact: true }).click();
    await expect(card.getByText(`Ordered twine in ${newer}.`)).toBeVisible();
    expect(problems()).toEqual([]);
  } finally {
    for (const id of ids) await page.request.delete(`/api/v2/sessions/${id}`, { headers });
  }
});
