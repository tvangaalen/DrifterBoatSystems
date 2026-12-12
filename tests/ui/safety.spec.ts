// The confirmations that guard the boat: the safe answer is the default button, and Escape, tapping outside and the
// safe button send nothing. Commands are captured by the fixtures, never sent.
import { test, expect, setUp, open, type Posted } from "./support";
import fs from "node:fs";
import path from "node:path";

const dialog = (page: import("@playwright/test").Page) => page.locator("#dlgSheet");
/** A recorded answer's body, to answer with a changed copy. */
const fixture = (name: string) => JSON.parse(JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8")).body);

test("Engine ECU off: default is Keep ECU ON, and declining sends nothing @iphone", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await open(page, "#power", "#eViews [data-view=now]");      // the controls are on Control
  const ecu = page.locator("#ec-engine_ecu");
  test.skip(!(await ecu.count()), "the mock has no Engine ECU switch");
  test.skip(!(await ecu.isChecked()), "the mock's Engine ECU is off");
  for (const decline of ["button", "Escape", "outside"]) {
    await expect(ecu).toBeChecked({ timeout: 10_000 });     // the next read from the server shows it on again
    await ecu.click({ force: true });
    await expect(dialog(page)).toContainText("Switch off Engine ECU?");
    await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Keep ECU ON");
    await expect(page.locator("#dlgSheet [data-default]")).toBeFocused();
    if (decline === "button") await page.locator("#dlgSheet [data-default]").click();
    else if (decline === "Escape") await page.keyboard.press("Escape");
    else await page.locator("#dialog").click({ position: { x: 5, y: 5 } });
    await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  }
  expect(posts).toEqual([]);
});

test("Battery discharge MOSFET off: default is Keep ON, and declining sends nothing", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await open(page, "#power", "#eViews [data-view=batt]");
  await expect(page.locator("#eBatt .pack #bms-d-1, #eBatt .pack [data-soc]")).toHaveCount(0);     // not in the pack tiles:
  await page.locator("#ePackFold summary").click();                                               // at the bottom of Pack details
  await expect(page.locator("#ePackFold tbody tr").last()).toContainText("Set SOC");
  const fet = page.locator("#ePackFold #bms-d-1");
  await expect(fet).toBeChecked();
  await fet.scrollIntoViewIfNeeded();
  for (const decline of ["button", "Escape"]) {
    await fet.click({ force: true });
    await expect(dialog(page)).toContainText("Switch off discharge on Battery 1?");
    await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Keep ON");
    if (decline === "button") await page.locator("#dlgSheet [data-default]").click();
    else await page.keyboard.press("Escape");
    await expect(page.locator("#dialog")).not.toHaveClass(/open/);
    await expect(fet).toBeChecked();
  }
  expect(posts).toEqual([]);
});

test("Set all SOC: Cancel the default; a curve or 100% sends no value (JSON null), a manual value its percent", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#power", "#eViews [data-view=batt]");
  const all = page.locator("[data-soc=all]");
  await all.click();
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Cancel");
  await page.keyboard.press("Escape"); await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  expect(posts).toEqual([]);
  await all.click();
  await page.locator("#dlgSheet [data-value='100']").click();
  await expect(page.locator("#toast")).toContainText("SOC written to all batteries");     // the server (and the mock) refuse {}
  expect(posts.map(p => [p.url, p.body])).toEqual([["/api/power/api/bms/set-all-soc/100", null]]);
  await expect(all).toBeEnabled();
  await all.click();
  await page.locator("#socManual").fill("80"); await page.locator("#socManualSet").click();
  await expect.poll(() => posts.map(p => [p.url, p.body]).at(-1)).toEqual(["/api/power/api/bms/set-all-soc/value", { percent: 80 }]);
  expect(errors).toEqual([]);
});

test("Overview: the Inverter button at the bottom of the tile; off asks first (Keep Inverter ON the default), on is sent at once", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await open(page, "#overview", null);
  const inv = page.locator("#ov-inverter");
  await expect(inv).toHaveText("Switch Inverter ON");                      // the mock's inverter is off
  await expect(inv).toHaveAttribute("aria-pressed", "false");
  await inv.click();
  await expect.poll(() => posts.map(p => [p.url, p.body])).toEqual([["/api/power/api/control/inverter", { enabled: true }]]);
  await page.route(/\/api\/power\/api\/energy$/, async r => {                // now it reads back on
    const b = fixture("power_api_energy.json"); b.combimaster.inverter_enabled = 1;
    await r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
  });
  await expect(inv).toHaveText("Switch Inverter OFF", { timeout: 10_000 });
  await expect(inv).toHaveAttribute("aria-pressed", "true");
  posts.length = 0;
  await inv.click();
  await expect(dialog(page)).toContainText("Switch off the Inverter?");
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Keep Inverter ON");
  await expect(page.locator("#dlgSheet [data-default]")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  expect(posts).toEqual([]);
});

test("Overview: the Energy tile's Charger box turns green with a plug while shore power is connected", async ({ page }) => {
  await setUp(page);
  await open(page, "#overview", null);
  const box = page.locator(".tile .minis .mini").filter({ hasText: "Charger" });
  await expect(box).toHaveCount(1);
  await expect(box).not.toHaveClass(/shore/);                               // the mock has no shore power
  await page.route(/\/api\/power\/api\/energy$/, async r => {
    const b = fixture("power_api_energy.json"); Object.assign(b.sources.shore, { connected: true, voltage: 231.4, current: 4.2, power: 970, input_frequency: 50 });
    await r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
  });
  await expect(box).toHaveClass(/shore/, { timeout: 10_000 });
  await expect(box).toHaveAttribute("title", "Shore power connected, 231 V");
  await expect(box.locator("svg use")).toHaveAttribute("href", "#i-plug");
});

test("Overview: the BoatGuard tile's Arm camera now is sent at once; Disarm asks first (Keep it armed the default); the washer's tile is last", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#overview", null);
  await expect(page.locator("#ovTiles > .tile").last().locator("a.tlink")).toHaveAttribute("href", "#washer");
  const cam = page.locator("#ovCam");
  await expect(cam).toHaveText("Arm camera now");                          // the mock's camera is disarmed
  await cam.click();
  await expect.poll(() => posts.map(p => [p.url, p.body])).toEqual([["/api/guard/api/camera", { armed: true }]]);
  await expect(page).toHaveURL(/#overview$/);                               // the button does not open the page under it
  await page.route(/\/api\/guard\/api\/status/, async r => {                // now it reads back armed, the phone away
    const b = fixture("guard_api_status.json"); b.camera.armed = true; b.present = false;
    await r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
  });
  await expect(cam).toHaveText("Disarm camera now", { timeout: 15_000 });
  posts.length = 0;
  await cam.click();
  await expect(dialog(page)).toContainText("Disarm the camera?");
  await expect(dialog(page)).toContainText("not arm it again until the phone is back");
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Keep it armed");
  await expect(page.locator("#dlgSheet [data-default]")).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  expect(posts).toEqual([]);
  await cam.click(); await page.locator("#dlgSheet button:not([data-default])").filter({ hasText: "Disarm" }).click();
  await expect.poll(() => posts.map(p => [p.url, p.body])).toEqual([["/api/guard/api/camera", { armed: false }]]);
  expect(errors).toEqual([]);
});

test("Anchor drag push: Emergency by default, its priority can be changed (asks first, Keep it an emergency); every alert may be an emergency", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#anchor", "#aViews [data-aview=settings]");
  await expect(page.locator("#as-push-pri-drag")).toHaveValue("2");
  await expect(page.locator("#as-push-pri-gps option")).toHaveText(["Lowest", "Quiet", "Normal", "High", "Emergency"]);   // all five, low to high
  await page.locator("#as-push-pri-gps").selectOption("2");
  await page.locator("[data-ntest=gps]").click();                                    // an emergency test asks first
  await expect(dialog(page)).toContainText("Send an emergency test?");
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Cancel");
  await page.keyboard.press("Escape"); await page.waitForTimeout(300); expect(posts).toEqual([]);
  await page.locator("[data-ntest=gps]").click(); await page.locator("#dlgSheet button:not([data-default])").click();
  await expect.poll(() => posts.at(-1)?.body).toMatchObject({ action: "push_test", key: "gps", priority: 2 });
  await page.locator("#as-push-pri-gps").selectOption("1"); posts.length = 0;
  await page.locator("#as-push-pri-drag").selectOption("1");
  await page.locator("[data-ntest=drag]").click();                                   // not an emergency now: a normal test push
  await expect.poll(() => posts.at(-1)?.body).toMatchObject({ action: "push_test", key: "drag", priority: 1 });
  const n = posts.length;
  await page.locator("#aSetSave").click();
  await expect(dialog(page)).toContainText("Anchor drag no longer an emergency?");
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Keep it an emergency");
  await page.keyboard.press("Escape");
  await page.waitForTimeout(300); expect(posts.length).toBe(n);                      // declined: nothing saved
  await page.locator("#aSetSave").click(); await page.locator("#dlgSheet button:not([data-default])").filter({ hasText: "Change it" }).click();
  await expect.poll(() => (posts.at(-1)?.body as any)?.settings).toMatchObject({ push_prio_drag: 1 });
  expect(errors).toEqual([]);
});

test("Overview: Anchor up asks first, Cancel the default; confirming raises it", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await page.route(/\/api\/anchor\/api\/state/, async r => {               // the anchor down (made-up position near the boat)
    const s = fixture("anchor_api_state.json"), p = (s.boat || {}).pos || { lat: 10.5, lon: -20.25 };
    s.anchor = { lat: p.lat - 0.0001, lon: p.lon, radius: 40, set_at: Date.now() / 1000 - 600, depth: 6.4 };
    await r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(s) });
  });
  await open(page, "#overview", null);
  const raise = page.locator("#ovRaise");
  await expect(raise).toBeVisible();
  for (const decline of ["button", "Escape"]) {
    await raise.click();
    await expect(dialog(page)).toContainText("Anchor up?");
    await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Cancel");
    await expect(page.locator("#dlgSheet [data-default]")).toBeFocused();
    if (decline === "button") await page.locator("#dlgSheet [data-default]").click(); else await page.keyboard.press("Escape");
    await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  }
  expect(posts).toEqual([]);
  await expect(page).toHaveURL(/#overview$/);                               // the button does not open the page under it
  await raise.click();
  await page.locator("#dlgSheet button:not([data-default])").filter({ hasText: "Anchor up – stop watch" }).click();
  await expect.poll(() => posts.map(p => [p.url, p.body])).toEqual([["/api/anchor/api/command", { action: "raise" }]]);
});

test("Overview: Drop anchor & start watch asks the distance ahead (30 m) and the radius (50 m), both to change; Cancel the default", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await open(page, "#overview", null);
  const drop = page.locator("#ovDrop");                                  // the mock's anchor is up
  await drop.click();
  await expect(page.locator("#qdAhead")).toHaveValue("30"); await expect(page.locator("#qdRad")).toHaveValue("50");
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Cancel");
  await page.keyboard.press("Escape");
  await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  expect(posts).toEqual([]);
  await drop.click();
  // the new pop-up, not the one still closing (on a slow runner the fill could land in the old one: CI 2026-11-19, -12-01)
  await expect(page.locator("#dialog")).toHaveClass(/open/); await expect(page.locator("#qdAhead")).toHaveValue("30");
  await expect(page.locator("#qdAhead")).toBeFocused();                 // the sheet's own focus has landed (one frame after opening)
  await page.locator("#qdAhead").fill("35"); await page.locator("#qdRad").fill("60");
  await expect(page.locator("#qdAhead")).toHaveValue("35"); await expect(page.locator("#qdRad")).toHaveValue("60");
  await page.locator("#dlgSheet button:not([data-default])").filter({ hasText: "Drop anchor" }).click();
  await expect.poll(() => posts.map(p => [p.url, p.body])).toEqual([["/api/anchor/api/command", { action: "drop", mode: "ahead", distance: 35, radius: 60 }]]);
});

test("A pop-up's own focus never takes a field tapped in its first frame away (typing stays in that field)", async ({ page }) => {
  await setUp(page, { posts: [] });
  await open(page, "#overview", null);
  // the click opens the sheet synchronously; the radius field gets the focus before the sheet's next-frame focus runs
  await page.evaluate(() => { (document.getElementById("ovDrop") as HTMLButtonElement).click(); (document.getElementById("qdRad") as HTMLInputElement).focus(); });
  await page.evaluate(() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r))));
  await expect(page.locator("#qdRad")).toBeFocused();
  await page.keyboard.press("Escape");
});

test("Energy settings: a mode at shore power is off by default; switching it on asks first (Cancel the default) and lists what the mode does", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  // a command answers like the server does (the setting as saved), not the generic {ok: true}: the page draws the card from it
  await page.route(/\/api\/power\/api\/shore-auto/, async r => {
    if (r.request().method() !== "POST") return r.fallback();
    const body = r.request().postDataJSON(); posts.push({ url: new URL(r.request().url()).pathname, body });
    await r.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ ...fixture("power_api_shore-auto.json"), ...body }) });
  });
  await open(page, "#power", "#eViews [data-view=settings]");
  const sw = page.locator("#esa-on");
  await expect(sw).not.toBeChecked();
  await expect(page.locator("#esa-mode option")).toHaveText(["Generator", "Marina"]);   // the two modes that switch the Charger House on
  await sw.click({ force: true });
  await expect(dialog(page)).toContainText("Switch on Generator mode at shore power?");
  await expect(dialog(page)).toContainText("Charger House ON");
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Cancel");
  await page.keyboard.press("Escape");
  await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  await expect(sw).not.toBeChecked(); expect(posts).toEqual([]);
  await sw.click({ force: true }); await page.locator("#dlgSheet button:not([data-default])").click();
  await expect.poll(() => posts.map(p => [p.url, p.body])).toEqual([["/api/power/api/shore-auto", { on: true }]]);
  await page.locator("#esa-mode").selectOption("marina");
  await expect.poll(() => posts.at(-1)?.body).toEqual({ mode: "marina" });
  expect(errors).toEqual([]);
});

test("Switch all systems off: default is Leave on, and declining sends nothing", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await open(page, "#system", null);
  await page.locator("#sysOff").click();
  await expect(dialog(page)).toContainText("Switch all systems off?");
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Leave on");
  await expect(page.locator("#dlgSheet [data-default]")).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  expect(posts).toEqual([]);
});

test("Restart a module: Cancel is the default", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await open(page, "#system", null);
  await page.locator('[data-restart="energy"]').click();
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Cancel");
  await page.keyboard.press("Escape");
  expect(posts).toEqual([]);
});

test("Back-up: Back up now and Save send one request each; Restore asks first (Cancel the default)", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await page.route(/\/api\/backup\/(now|restore)$/, route => {
    const url = new URL(route.request().url()), body = route.request().postDataJSON();
    posts.push({ url: url.pathname, body });
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(url.pathname.endsWith("now")
      ? { name: "drifter-backup-20261119-120000", dest: "C:\\DrifterBackups", copied: ["a", "b"], missing: [], error: null, ok: true }
      : { name: body.name, restored: ["enginelog/log.json"], unchanged: [], restarted: ["enginelog"], not_restarted: [], before: "drifter-backup-20261119-120100" }) });
  });
  await open(page, "#system", null);
  await expect(page.locator("#sysBkSt")).toContainText("Last back-up");
  await expect(page.locator("#sysBkSt")).toContainText("Next");
  await page.locator("#sysBackup").click();
  await expect(page.locator("#toast")).toContainText("2 files backed up to C:\\DrifterBackups\\drifter-backup-20261119-120000");

  await page.locator("#sysBkAt").fill("3:00");
  await page.locator("#sysBkSave").click();
  await expect(page.locator("#toast")).toContainText("HH:MM");
  await page.locator("#sysBkAt").fill("04:30");
  await page.locator("#sysBkKeep").fill("14");
  await page.locator("#sysBkSave").click();
  await expect(page.locator("#toast")).toContainText("Back-up settings saved");

  await page.locator("#sysBkWhat").selectOption("maintenance");
  await page.locator("#sysBkRestore").click();
  await expect(dialog(page)).toContainText("Restore the back-up of");
  await expect(dialog(page)).toContainText("The engine log replaces the current one");
  await expect(dialog(page)).not.toContainText("keys and tokens in it");
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Cancel");
  await page.keyboard.press("Escape");
  await expect(page.locator("#dialog")).not.toHaveClass(/open/);
  expect(posts.map(p => p.url)).toEqual(["/api/backup/now", "/api/backup/settings"]);
  expect(posts[1].body).toEqual({ dest: "C:\\DrifterBackups", daily: true, at: "04:30", keep: 14 });

  await page.locator("#sysBkRestore").click();
  await page.locator("#dlgSheet button", { hasText: "Restore" }).click();
  await expect(page.locator("#toast")).toContainText("1 files restored; restarting enginelog");
  expect(posts[2]).toEqual({ url: "/api/backup/restore", body: { name: "drifter-backup-20261101-030000", what: "maintenance" } });
});

test("Alerts: Send test sends one request", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await open(page, "#system", null);
  await page.locator("#sysAlertTest").click();
  await expect(page.locator("#toast")).toContainText("Test alert sent");
  expect(posts.map(p => p.url)).toEqual(["/api/alerts/test"]);
});

test("Pushover: the keys are typed hidden and sent once, the page only shows their last 4; alerts keep priority and sound", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await open(page, "#system", null);
  await expect(page.locator("#sysPushTok")).toHaveAttribute("type", "password");
  await expect(page.locator("#sysPushTok")).toHaveAttribute("placeholder", "…ab12");
  await page.locator("#sysPushTok").fill("short"); await page.locator("#sysPushSave").click();
  await expect(page.locator("#toast")).toContainText("30 letters"); expect(posts).toEqual([]);
  await page.locator("#sysPushTok").fill("a".repeat(30)); await page.locator("#sysPushSave").click();  // privacy: ok
  await expect.poll(() => posts.map(p => p.url)).toEqual(["/api/alerts/keys"]);
  expect(posts[0].body).toEqual({ app_token: "a".repeat(30), user_key: "" });
  await expect(page.locator("#toast")).toContainText("Pushover keys saved");
  await page.locator("#sasnd-back").selectOption("bike"); await page.locator("#sapri-back").selectOption("-1");
  await page.locator("#sysAlertSave").click();
  await expect.poll(() => posts.length).toBe(2);
  expect((posts[1].body as any).prefs.back).toEqual({ on: true, priority: -1, sound: "bike" });
  await expect(page.locator("#saon-down")).toBeChecked();                           // every alert has its own switch
  await expect(page.locator("#sapri-back option")).toHaveText(["Lowest", "Quiet", "Normal", "High", "Emergency"]);   // emergency too
  await page.locator("#sysAlertRows [data-ntest=down]").click();                   // each alert has its own Test
  await expect.poll(() => posts.at(-1)?.url).toBe("/api/alerts/test");
  expect(posts.at(-1)!.body).toEqual({ event: "down", sound: "", priority: 0 });
  const n = posts.length;
  await page.locator("#sapri-down").selectOption("2"); await page.locator("#sysAlertRows [data-ntest=down]").click();
  await expect(dialog(page)).toContainText("Send an emergency test?");          // as an emergency it asks first
  await expect(page.locator("#dlgSheet [data-default]")).toHaveText("Cancel");
  await page.keyboard.press("Escape"); await page.waitForTimeout(300); expect(posts.length).toBe(n);
});

test("BoatGuard: Monitoring and Settings; the camera test and the log are on Settings, with a Test per notification", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#guard", null);
  await expect(page.locator("#gViews [data-gview=mon]")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("#gHero")).toBeVisible();
  await expect(page.locator("#gTest")).toBeHidden(); await expect(page.locator("#gLogFold")).toBeHidden();
  await page.locator("#gViews [data-gview=set]").click();
  await expect(page.locator("#gTest")).toBeVisible(); await expect(page.locator("#gSet")).toBeVisible();
  await expect(page.locator("#gLogFold")).toBeVisible(); await expect(page.locator("#gLogFold")).not.toHaveAttribute("open", "");
  await expect(page.locator("#gHero")).toBeHidden();
  await expect(page.locator("#gSounds button", { hasText: "Test" })).toHaveCount(3);
  expect(errors).toEqual([]);
});

test("Anchor watch: a Test per push alert; anchor drag's is the emergency test alarm and asks first (Cancel)", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { posts });
  await open(page, "#anchor", "#aViews [data-aview=settings]");
  await page.locator("[data-ntest=depth]").click();
  await expect.poll(() => posts.at(-1)?.body).toMatchObject({ action: "push_test", key: "depth" });
  const n = posts.length;
  await page.locator("[data-ntest=drag]").click();
  await expect(dialog(page)).toContainText("Send a real test alarm?"); await page.keyboard.press("Escape");
  await page.waitForTimeout(300); expect(posts.length).toBe(n);                      // declined: nothing sent
  expect(errors).toEqual([]);
});

test("Washer: Set program greys out Start now and Schedule until the washer confirms", async ({ page }) => {
  const posts: Posted[] = [];
  await setUp(page, { posts });
  await page.route(/\/api\/washer\/api\/status/, async r => { await new Promise(res => setTimeout(res, 1500)); await r.fallback(); });   // a slow washer
  await open(page, "#washer", null);
  await expect(page.locator("#wStart")).toBeEnabled();
  await page.locator("#wSet").click();
  await expect(page.locator("#wStart")).toBeDisabled();
  await expect(page.locator("#wSched")).toBeDisabled();
  await expect(page.locator("#wSetMsg")).toContainText("applied", { timeout: 15_000 });
  await expect(page.locator("#wStart")).toBeEnabled();
  expect(posts.map(p => p.url)[0]).toMatch(/^\/api\/washer\/api\/program\//);
});
