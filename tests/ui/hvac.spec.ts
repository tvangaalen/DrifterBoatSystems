// HVAC (mockup 4 of 2026-12-08): the mode buttons send at once, from the tile and the page; the day/night strip, the
// minutes on per hour (today, yesterday, 7 days) and the safety chips; the settings are saved with one Save, switching
// the frost guard off asks first (Keep it on the default); a device's local key is typed hidden and never shown.
import { test, expect, setUp, open, type Posted } from "./support";

test("HVAC: the tile and the page send the mode; the page shows the thermostat, day and night, minutes on and safety", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#overview", null);
  const tile = page.locator("#ovTiles .tile").filter({ has: page.locator("a[href='#hvac']") });
  await expect(tile).toContainText("17.4 °C"); await expect(tile).toContainText("Heating"); await expect(tile).toContainText("Safety OK");
  await expect(tile.locator("[data-hmode=auto]")).toHaveAttribute("aria-pressed", "true");
  await tile.locator("[data-hmode=off]").click();
  await expect.poll(() => posts.map(p => [p.url, (p.body as any).mode])).toEqual([["/api/hvac/api/mode", "off"]]);
  await expect(page).toHaveURL(/#overview/);                          // the button, not the link under it

  await open(page, "#hvac", null);
  await expect(page.locator(".hstrip .d")).toContainText("Day 20.0");
  await expect(page.locator(".hbars div")).toHaveCount(24);
  await expect(page.locator(".hchips .chip.bad")).toHaveCount(0);
  await expect(page.locator("#hLogFold")).not.toHaveAttribute("open", "");    // the log is folded by default
  await page.locator("[data-hspan=week]").click();
  await expect(page.locator(".hbars div")).toHaveCount(7);
  await page.locator(".hmode.big [data-hmode=on]").click();
  await expect.poll(() => posts.at(-1)?.body).toEqual({ mode: "on" });
  expect(errors).toEqual([]);
});

test("HVAC settings: one Save, the frost guard asks first, the local key is typed hidden and sent once", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#hvac", "#hViews [data-hview=settings]");
  await expect(page.locator("#hSave")).toBeDisabled();
  await page.locator("#hs_day_c").fill("40");
  await expect(page.locator("#hSetMsg")).toContainText("Day temperature"); await expect(page.locator("#hSave")).toBeDisabled();
  await page.locator("#hs_day_c").fill("21");
  await page.locator("#hs_frost_on").uncheck({ force: true });
  await page.locator("#hSave").click();
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Keep it on"); await expect(page.locator("#dlgSheet [data-default]")).toBeFocused();
  await page.locator("#dlgSheet [data-default]").click();
  expect(posts).toEqual([]);
  await page.locator("#hs_frost_on").check({ force: true });
  await page.locator("#hSave").click();
  await expect.poll(() => posts.length).toBe(1);
  const b = posts[0].body as any;
  expect(posts[0].url).toBe("/api/hvac/api/settings");
  expect([b.day_c, b.max_on_s, b.frost_on, b.notify.safety.priority]).toEqual([21, 10800, true, 1]);

  const key = page.locator("#hd_switch_key");
  await expect(key).toHaveAttribute("type", "password");
  await expect(key).toHaveAttribute("placeholder", /saved …/);
  const html = await page.content(); expect(html).not.toContain("MockLocalKey0000");
  await key.fill("Kx9pq2Lm4Rt8vWzQ");
  await page.locator("form[data-dev=switch] button[type=submit]").click();
  await expect.poll(() => posts.at(-1)?.url).toBe("/api/hvac/api/devices/switch");
  expect((posts.at(-1)?.body as any).key).toBe("Kx9pq2Lm4Rt8vWzQ");
  expect(errors).toEqual([]);
});
