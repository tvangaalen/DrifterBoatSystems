// HVAC (mockup 4 of 2026-12-08): the mode buttons send at once, from the tile and the page; the day/night strip, the
// the Temperature chart (today, yesterday, 7 days) and the safety chips; the settings are saved with one Save, switching
// the frost guard off asks first (Keep it on the default); a device's local key is typed hidden and never shown.
import fs from "node:fs";
import path from "node:path";
import { test, expect, setUp, open, type Posted } from "./support";

test("HVAC: the tile and the page send the mode; the page shows the thermostat, day and night, the temperature chart and safety", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#overview", null);
  const tile = page.locator("#ovTiles .tile").filter({ has: page.locator("a[href='#hvac']") });
  await expect(tile.locator(".hstate.htop")).toContainText("Heating for"); await expect(tile.locator(".dial .hum")).toContainText("humidity"); await expect(tile).not.toContainText("On lasts"); await expect(tile).toContainText("Safety OK");
  await expect(tile.locator("[data-hmode=auto]")).toHaveAttribute("aria-pressed", "true");
  await expect(tile.locator(".hmain .dial")).toHaveCount(1); await expect(tile.locator("[data-hstep]")).toHaveCount(2);   // the same thermostat as the page
  await expect(tile.locator("h3")).toHaveText("Heater");
  await expect(tile.locator("[data-hper=day]")).toHaveAttribute("aria-pressed", "true");   // Day / Night follows the clock
  await tile.locator("[data-hmode=off]").click();
  await expect.poll(() => posts.map(p => [p.url, (p.body as any).mode])).toEqual([["/api/hvac/api/mode", "off"]]);
  await expect(page).toHaveURL(/#overview/);                          // the button, not the link under it

  await open(page, "#hvac", null);
  await expect(page.locator("#hBody .hmain.htile")).toHaveCount(1); await expect(page.locator("#hBody .hmain .dial .hum")).toHaveCount(1);   // the same thermostat as the tile
  await expect(page.locator("#hdn_day_from_t")).toHaveText("07:00"); await expect(page.locator(".hdnbar .hknob")).toHaveCount(2);   // a sun and a moon on the 24-hour bar
  await expect(page.locator(".hchart .tl")).toHaveCount(1); await expect(page.locator(".hchart .tb")).toHaveCount(1);
  await expect(page.locator(".hchart .th")).toHaveCount(1); await expect(page.locator(".hchart rect.ton")).not.toHaveCount(0);   // the heater-on ribbon between the panels
  await expect(page.locator(".hleg")).toHaveText(/Temperature.*Heater on.*Switch band.*Humidity/);
  await expect(page.locator("#hEnergy .hepow .num")).toHaveText(/^\d+$/); await expect(page.locator("#hEnergy .hest .stat")).toHaveCount(3);   // Energy use: power now, kWh today / yesterday / 7 days
  await expect(page.locator("#hEnergy rect.hebar")).not.toHaveCount(0);
  await page.locator("[data-hespan=week]").click();
  await expect(page.locator("#hEnergy rect.hebar")).toHaveCount(7); await expect(page.locator("#hEnergy rect.hebar:not(.dim)")).toHaveCount(1);   // today highlighted
  await expect(page.locator(".hchips .chip.bad")).toHaveCount(0);
  await expect(page.locator("#hLogFold")).not.toHaveAttribute("open", "");    // the log is folded by default
  await page.locator("[data-hspan=week]").click();
  await expect(page.locator(".card:not(#hEnergy) .hchart text", { hasText: /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun)$/ })).toHaveCount(7);
  await page.locator("#hBody [data-hmode=on]").click();
  await expect.poll(() => posts.at(-1)?.body).toEqual({ mode: "on" });
  expect(errors).toEqual([]);
});

test("HVAC settings: one Save, the frost guard asks first, Shore power only is sent, the local key is typed hidden and sent once", async ({ page }) => {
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
  await page.locator("#hs_shore_only").check({ force: true });
  await page.locator("#hSave").click();
  await expect.poll(() => posts.length).toBe(1);
  const b = posts[0].body as any;
  expect(posts[0].url).toBe("/api/hvac/api/settings");
  expect([b.day_c, b.max_on_s, b.frost_on, b.shore_only, b.notify.safety.priority]).toEqual([21, 10800, true, true, 1]);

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

test("HVAC Shore power only: without shore power the heater is held off and shown so; switching it off asks first", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "hvac_api_status.json"), "utf8"));
  const st = JSON.parse(fx.body);
  st.settings.shore_only = true; st.shore = { connected: false, read_at: st.now, error: null };
  st.switch.on = false; st.on_for_s = null; st.decision = { ...st.decision, on: false, reason: "Shore power only: no shore power", hold: "shore" };
  await page.route(/\/api\/hvac\/api\/status/, r => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(st) }));
  await open(page, "#hvac", null);
  await expect(page.locator(".hchips .chip.warn")).toContainText(["No shore power: held off"]);
  await expect(page.locator(".hmain .dial .top")).toHaveText("no shore power");
  await page.locator("#hViews [data-hview=settings]").click();
  await expect(page.locator("#hs_shore_only")).toBeChecked();
  await page.locator("#hs_shore_only").uncheck({ force: true });
  await page.locator("#hSave").click();
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Keep it on"); await expect(page.locator("#dlgSheet [data-default]")).toBeFocused();
  await page.locator("#dlgSheet [data-default]").click();
  expect(posts).toEqual([]);
  expect(errors).toEqual([]);
});

test("HVAC: a sensor that refuses its key shows why on the page, the tile keeps it short", async ({ page }) => {
  const errors = await setUp(page, {});
  const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "hvac_api_status.json"), "utf8"));
  const st = JSON.parse(fx.body);
  st.sensor = { temp: null, humidity: null, read_at: null, error: "Check device key or version" };
  st.switch.on = false; st.on_for_s = null; st.decision = { ...st.decision, on: false, reason: "No fresh temperature reading", safety: "stale" };
  await page.route(/\/api\/hvac\/api\/status/, r => r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(st) }));
  await open(page, "#hvac", null);
  await expect(page.locator(".hchips .chip.bad").first()).toHaveText("No sensor reading: Check device key or version");
  await open(page, "#overview", null);
  const tag = page.locator('.tile:has(a[href="#hvac"]) .th .badge.tag');
  await expect(tag).toHaveText("No sensor reading"); await expect(tag).toHaveClass(/bad/);
  await expect(tag).toHaveAttribute("title", "No sensor reading: Check device key or version");
  expect(errors).toEqual([]);
});

test("HVAC: the Day and night sliders move the times in steps of 15 min; Save sends both, Cancel sends nothing", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#hvac", null);
  await expect(page.locator("#hDNbtns")).toBeHidden();
  await page.locator("#hdn_day_from").fill("465");
  await expect(page.locator("#hdn_day_from_t")).toHaveText("07:45");
  await expect(page.locator("#hDNbtns")).toBeVisible();
  await page.locator("#hDNcancel").click();
  await expect(page.locator("#hDNbtns")).toBeHidden();
  expect(posts).toEqual([]);
  await page.locator("#hdn_night_from").fill("1350");
  await expect(page.locator("#hdn_night_from_t")).toHaveText("22:30");
  await page.waitForTimeout(6000);                 // a poll in between keeps the moved slider
  await expect(page.locator("#hdn_night_from_t")).toHaveText("22:30");
  await page.locator("#hDNsave").click();
  await expect.poll(() => posts.length).toBe(1);
  expect(posts[0].url).toContain("/api/hvac/api/settings");
  expect(Object.keys(posts[0].body as object).sort()).toEqual(["day_from", "night_from"]); expect((posts[0].body as any).night_from).toBe("22:30");
  expect(errors).toEqual([]);
});

test("HVAC: − and + beside the dial change the target of the period now in 0.5 °C steps; a few taps are one save", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#hvac", null);
  await expect(page.locator(".hmain .dial .big")).toHaveText("20");
  await page.locator("[data-hstep='1']").click(); await page.locator("[data-hstep='1']").click(); await page.locator("[data-hstep='1']").click();
  await expect(page.locator(".hmain .dial .big")).toHaveText("21.5");
  await expect.poll(() => posts.length).toBe(1);
  expect(posts[0].url).toContain("/api/hvac/api/settings"); expect(posts[0].body).toEqual({ day_c: 21.5 });
  await page.locator("[data-hstep='-1']").click();
  await expect.poll(() => posts.length).toBe(2);
  expect(posts[1].body).toEqual({ day_c: 19.5 });             // the fixture still says 20: one step down from there
  expect(errors).toEqual([]);
});

test("Heater: − on the Overview tile changes the target without opening the page", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#overview", null);
  const tile = page.locator("#ovTiles .tile").filter({ has: page.locator("a[href='#hvac']") });
  await tile.locator("[data-hstep='-1']").click();
  await expect.poll(() => posts.map(p => p.body)).toEqual([{ day_c: 19.5 }]);
  await expect(page).toHaveURL(/#overview/);
  expect(errors).toEqual([]);
});

test("Heater: Night picked on the tile shows the night target and − / + change it; Day again follows the clock", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#overview", null);
  const tile = page.locator("#ovTiles .tile").filter({ has: page.locator("a[href='#hvac']") });
  await tile.locator("[data-hper=night]").click();
  await expect(tile.locator("[data-hper=night]")).toHaveAttribute("aria-pressed", "true");
  await expect(tile.locator(".dial .top")).toHaveText("night set to"); await expect(tile.locator(".dial .big")).toHaveText("16");
  await tile.locator("[data-hstep='1']").click();
  await expect.poll(() => posts.map(p => p.body)).toEqual([{ night_c: 16.5 }]);
  await tile.locator("[data-hper=day]").click();
  await expect(tile.locator("[data-hper=day]")).toHaveAttribute("aria-pressed", "true"); await expect(tile.locator(".dial .big")).toHaveText("20");
  await expect(page).toHaveURL(/#overview/);
  expect(errors).toEqual([]);
});

test("HVAC: the dial's rim handle drags the target (sent once, after letting go); a tap in the middle of the tile's dial opens the page", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#overview", null);
  const tile = page.locator("#ovTiles .tile").filter({ has: page.locator("a[href='#hvac']") });
  const dial = tile.locator(".dial[data-hdial]"); await expect(dial.locator(".dknob")).toHaveCount(1); await dial.scrollIntoViewIfNeeded();
  const k = (await dial.locator(".dknob").boundingBox())!, b = (await dial.boundingBox())!;
  const cx = b.x + b.width / 2, cy = b.y + b.height / 2, a = (135 + (22 - 5) / 25 * 270) * Math.PI / 180;   // 22 °C on the 270° arc
  await page.mouse.move(k.x + k.width / 2, k.y + k.height / 2); await page.mouse.down();
  await page.mouse.move(cx + b.width * 0.42 * Math.cos(a), cy + b.width * 0.42 * Math.sin(a), { steps: 8 });
  await expect(dial.locator(".dhalo")).toHaveCount(1); await expect(dial.locator(".big")).toHaveText("22");
  await page.mouse.up();
  await expect(tile.locator(".dial .dhalo")).toHaveCount(0);
  await expect.poll(() => posts.map(p => [p.url, p.body])).toEqual([["/api/hvac/api/settings", { day_c: 22 }]]);
  await expect(page).toHaveURL(/#overview/);
  await page.mouse.click(cx, cy);
  await expect(page).toHaveURL(/#hvac/);
  await expect(page.locator("#hBody .dial[data-hdial] .dknob")).toHaveCount(1);
  expect(errors).toEqual([]);
});
