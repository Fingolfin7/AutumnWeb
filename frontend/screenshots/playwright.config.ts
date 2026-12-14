import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, devices } from "@playwright/test";

/* Captures the README screenshots into docs/screenshots/ from the fictional
   demo account. The server is the e2e one (e2e/server.mjs): the built app on a
   throwaway SQLite database in the OS temp dir, seeded by seed_demo. A fresh
   Chromium profile is used, never a browser profile from this machine.

     cd frontend
     PYTHON=../.venv/Scripts/python.exe npm run screenshots
*/
const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const port = Number(process.env.SCREENSHOT_PORT ?? 8797);
const baseURL = `http://127.0.0.1:${port}`;

export default defineConfig({
  testDir: ".",
  testMatch: /capture\.spec\.ts/,
  outputDir: path.join(frontendDir, "test-results", "screenshots"),
  workers: 1,
  timeout: 180_000,
  expect: { timeout: 15_000 },
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL,
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: 1,
    timezoneId: "UTC",
    colorScheme: "dark",
  },
  webServer: {
    command: "node e2e/server.mjs",
    cwd: frontendDir,
    env: { E2E_PORT: String(port) },
    url: `${baseURL}/healthz/`,
    reuseExistingServer: false,
    timeout: 240_000,
    stdout: "ignore",
    stderr: "pipe",
  },
});
