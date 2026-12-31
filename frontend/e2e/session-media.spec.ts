import { expect, test } from "@playwright/test";
import { discardTimers, pickProject } from "./helpers";

test.use({ launchOptions: { args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] } });

test("review and recover media, stop without text and play on demand", async ({ page, isMobile }) => {
  test.setTimeout(80000);
  await discardTimers(page);
  await page.goto("/start_timer/");
  await pickProject(page, "Garden Planner App");
  await page.getByRole("button", { name: "Start timer" }).click();
  await expect(page).toHaveURL(/timers\/$/);
  const stop = page.getByRole("article", { name: "Running timer: Garden Planner App" }).getByRole("link", { name: "Stop" });
  // Offline-first starts use a temporary negative ID until the server responds.
  await expect(stop).toHaveAttribute("href", /^\/stop_timer\/\d+\/$/);
  await stop.click();
  await expect(page).toHaveURL(/stop_timer/);
  const id = page.url().split("/").at(-2);
  const chooser = page.waitForEvent("filechooser");
  await page.getByText("Add image", { exact: true }).click({ timeout: 7500 });
  await (await chooser).setFiles({
    name: "forest.png", mimeType: "image/png",
    buffer: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAQAAAAECAIAAAAmkwkpAAAAEklEQVR4nGNkaGCAAyYEEx8HABoEAIgBCl8RAAAAAElFTkSuQmCC", "base64")
  });
  await page.getByLabel("Image caption").fill("Forest trail");
  await page.getByRole("button", { name: /Record 2 min max/ }).click();
  await expect(page.getByText(/Stop recording/)).toBeVisible();
  const wave = page.locator(".live-waveform path");
  await expect(wave).toBeVisible();
  await expect.poll(() => wave.getAttribute("d")).toMatch(/v\d+\./);
  await page.getByText(/Stop recording/).click();
  await expect(page.getByText("Download clip")).toBeVisible();
  await expect(page.getByRole("radio", { name: "Audio only" })).toBeChecked();
  await expect(page.getByRole("radio", { name: "Audio + transcript" })).toBeDisabled();
  await expect(page.getByRole("radio", { name: "Transcript only" })).toBeDisabled();
  await page.reload();
  await expect(page.getByLabel("Image caption")).toHaveValue("Forest trail");
  await expect(page.locator(".media-draft audio")).toHaveCount(1);
  await page.getByRole("button", { name: "Stop timer" }).click();
  await expect(page).toHaveURL(/timers\/$/);
  const urls: string[] = [];
  page.on("request", r => { if (r.url().includes("session-media/")) urls.push(r.url()); });
  await page.goto("/update_session/" + id + "/");
  const thumb = page.locator(".media-thumb");
  const caption = page.locator(".media-photo figcaption");
  await expect(thumb).toBeVisible();
  await expect(caption).toBeHidden();
  if (!isMobile) {
    await thumb.hover();
    await expect(caption).toBeVisible();
  }
  await expect(page.getByRole("button", { name: /Play 0:/ })).toBeVisible();
  expect(urls.filter(u => !u.includes("thumb"))).toEqual([]);
  await page.getByRole("button", { name: /Play 0:/ }).click();
  await expect.poll(() => urls.filter(u => !u.includes("thumb")).length).toBeGreaterThan(0);
  await page.locator(".media-thumb").click();
  await expect(page.getByRole("dialog", { name: "Image viewer" })).toBeVisible();
  await expect(page.getByRole("dialog", { name: "Image viewer" })).toContainText("Forest trail");
  await page.keyboard.press("Escape");
  await page.goto("/sessions/");
  await page.getByRole("radio", { name: "2-line preview" }).check();
  await page.getByRole("button", { name: "2 attachments" }).first().click();
  await expect(page.locator(".session-media figcaption").first()).toHaveText("Forest trail");
  await page.getByRole("radio", { name: "Full notes" }).check();
});

test("Settings AI shows transcription usage and provider history", async ({ page }) => {
  test.setTimeout(60000);
  await page.goto("/settings/ai/");
  await expect(page.getByText("Audio transcription · gpt-transcribe")).toBeVisible();
  await expect(page.getByText("Luna and other provider calls")).toBeVisible();
  await page.getByRole("link", { name: "30 days" }).click();
  await expect(page).toHaveURL(/settings\/ai\/\?days=30/);
});

test("two minute auto-stop retains a playable clip and the server accepts it", async ({ page, isMobile }) => {
  test.skip(isMobile || !process.env.E2E_LONG_AUDIO, "Opt in to a real-time two-minute recording");
  test.setTimeout(200000);
  const sessions = await (await page.request.get("/api/v2/sessions/?limit=1")).json();
  const id = sessions.sessions[0].id;
  await page.goto("/update_session/" + id + "/");
  await page.getByRole("button", { name: /Record 2 min max/ }).click();
  await expect(page.getByText(/Stop recording/)).toBeVisible();
  await expect(page.getByText("Download clip")).toBeVisible({ timeout: 132000 });
  const seconds = await page.locator(".media-draft audio").evaluate(el => (el as HTMLAudioElement).duration);
  expect(seconds).toBeGreaterThan(115);
  expect(seconds).toBeLessThanOrEqual(120);
  const saved = page.waitForResponse(r => r.url().endsWith("/media/") && r.request().method() === "POST");
  await page.getByRole("button", { name: "Save changes" }).click();
  expect((await saved).status()).toBe(200);
  await expect(page.getByText("Download clip")).toHaveCount(0);
});

test("pasted screenshot survives a failed upload and retries without another stop", async ({ page }) => {
  test.setTimeout(80000);
  await discardTimers(page);
  await page.goto("/start_timer/");
  await pickProject(page, "Garden Planner App");
  await page.getByRole("button", { name: "Start timer" }).click();
  await expect(page).toHaveURL(/timers\/$/);
  const stop = page.getByRole("article", { name: "Running timer: Garden Planner App" }).getByRole("link", { name: "Stop" });
  // Offline-first starts use a temporary negative ID until the server responds.
  await expect(stop).toHaveAttribute("href", /^\/stop_timer\/\d+\/$/);
  await stop.click();
  const note = page.getByRole("textbox", { name: "Note", exact: true });
  await expect(page.getByLabel("Add image")).toBeEnabled();
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  await page.evaluate(() => navigator.clipboard.writeText("Keep this note"));
  await note.press("ControlOrMeta+v");
  await expect(note).toHaveValue("Keep this note");
  await page.evaluate(async () => {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 4;
    const png = await new Promise<Blob>(resolve => canvas.toBlob(blob => resolve(blob!)));
    await navigator.clipboard.write([new ClipboardItem({ "image/png": png })]);
  });
  await note.press("ControlOrMeta+v");
  await expect(page.getByAltText("Image preview")).toBeVisible();
  await expect(note).toHaveValue("Keep this note");
  await page.getByLabel("Image caption").fill("After reconnect");
  // The server committed the upload but the browser never saw the response.
  await page.route("**/sessions/*/media/", async route => {
    await route.fetch();
    await route.abort();
  }, { times: 1 });
  await page.getByRole("button", { name: "Stop timer" }).click();
  await expect(page).toHaveURL(/update_session/);
  await page.goto("/sessions/");
  await page.getByRole("link", { name: /Review draft/ }).first().click();
  await expect(page.getByLabel("Image caption")).toHaveValue("After reconnect");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByLabel("Image caption")).toHaveCount(0);
  await page.reload();
  await expect(page.getByRole("textbox", { name: "Note", exact: true })).toHaveValue("Keep this note");
  await expect(page.locator(".session-media figcaption")).toHaveCount(1);
  await expect(page.locator(".session-media figcaption")).toHaveText("After reconnect");
});
