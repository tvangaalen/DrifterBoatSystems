// The washer's Overview tile (mockup 9 of 2026-12-09): one button that follows the washer. Off: Power on & start, ready:
// Start now (both POST /api/power-start), washing: Pause, paused: Resume; none with a fault or an open door.
import fs from "node:fs";
import path from "node:path";
import { test, expect, setUp, open, type Posted } from "./support";

const fx = JSON.parse(JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "washer_api_status.json"), "utf8")).body);

test("Washer tile: the button follows the washer and sends at once, without opening the page", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  let st = { ...fx, power: true, status: 1, fault: 0 };
  await page.route(/\/api\/washer\/api\/status/, r => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(st) }));
  await open(page, "#overview", null);
  const b = page.locator("#ovWash");
  await expect(b).toHaveText(/Start now/);
  await b.click();
  await expect.poll(() => posts.map(p => p.url)).toEqual(["/api/washer/api/power-start"]);
  await expect(page).toHaveURL(/#overview/);
  st = { ...st, power: false, status: 0 }; await page.reload();
  await expect(b).toHaveText(/Power on & start/);
  st = { ...st, power: true, status: 7 }; await page.reload();
  await expect(b).toHaveText(/Pause/); await expect(b).toHaveAttribute("aria-pressed", "true");   // blue like the other tile buttons that are on
  await b.click(); await expect.poll(() => posts.at(-1)?.url).toBe("/api/washer/api/pause");
  st = { ...st, status: 26 }; await page.reload();
  await expect(b).toHaveText(/Resume/);
  await b.click(); await expect.poll(() => posts.at(-1)?.url).toBe("/api/washer/api/start");
  st = { ...st, status: 1, fault: 3 }; await page.reload();
  await expect(page.locator("#ovTiles .tile").filter({ has: page.locator("a[href='#washer']") })).toContainText("Close the door");
  await expect(b).toHaveCount(0);
  expect(errors).toEqual([]);
});
