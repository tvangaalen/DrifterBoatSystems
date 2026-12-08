// History charts: tapping a legend item shows only that series in that chart; tapping it again shows them all.
import { test, expect, setUp, open, type Posted } from "./support";
import fs from "fs";
import path from "path";

test("History: a legend tap shows one series on its own, a second tap all of them", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await open(page, "#power", "#eViews [data-view=history]");
  const leg = page.locator("#eChSocLeg");
  await expect(leg.locator("button")).toHaveCount(4);
  await leg.locator('[data-label="Battery 2"]').click();
  await expect(leg.locator('[data-label="Battery 2"]')).toHaveAttribute("aria-pressed", "true");
  await expect(leg.locator("button.off")).toHaveCount(3);
  await expect(page.locator("#eChSrcLeg button.off")).toHaveCount(0);     // the other charts keep all their series
  await leg.locator('[data-label="Battery 2"]').click();
  await expect(leg.locator("button.off")).toHaveCount(0);
  await expect(leg.locator('[aria-pressed="true"]')).toHaveCount(0);
  expect(errors).toEqual([]);
});

test("Energy opens on Batteries from the Overview, and History's Update reads the charts again", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await open(page, "#power", "#eViews [data-view=history]");
  await expect(page.locator("#eChSrc")).toBeVisible();
  const reads = [];
  page.on("request", r => { if (r.url().includes("/api/history/chart-data")) reads.push(r.url()); });
  await page.locator("#eHistUpd").click();
  await expect.poll(() => reads.length).toBeGreaterThan(0);
  await expect(page.locator("#eHistUpd")).toBeEnabled();
  await page.goto("/#overview");
  await page.locator("#ovTiles a[href='#power']").click();
  await expect(page.locator("#eViews button").first()).toHaveAttribute("data-view", "batt");       // Batteries is the first button
  await expect(page.locator("#eViews [data-view=batt]")).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator("#eBatt")).toBeVisible();
  await expect(page.locator("#eBatt .others .other")).toHaveCount(3);                               // house, start, bow: the same tile
  await expect(page.locator("#eBatt .others .other").first()).toContainText("House bank");
  await expect(page.locator("#eBatt .bankbox h3")).toHaveText("House bank details");
  const pack = page.locator("#eBatt .pack").first();                                                   // a battery with the %, cells around their average
  await expect(pack.locator(".battsoc")).toHaveCount(1);
  await expect(pack.locator(".meter")).toHaveCount(0);
  await expect(pack.locator(".celldev")).toContainText("Avg");
  await expect(pack).not.toContainText("Read ");                                                       // when it was read: in Pack details
  await expect(page.locator("#ePackFold tbody tr").first()).toContainText("Read");
  await page.locator("#eViews [data-view=now]").click();
  await expect(page.locator("#eNow")).toBeVisible();
  await expect(page.locator("#eNow .tile.bank")).toHaveCount(0);                                    // no House bank tile on Control
  expect(errors).toEqual([]);
});

test("History: Energy in this period follows the zoom; the battery health report folds", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await open(page, "#power", "#eViews [data-view=history]");
  await expect(page.locator("#eContrib .sankey")).toBeVisible();
  const asked: string[] = [];
  page.on("request", r => { if (r.url().includes("/api/history/contributions")) asked.push(decodeURIComponent(r.url())); });
  await page.locator("#eZA").fill("500");
  await page.locator("#eZA").dispatchEvent("input");
  await expect.poll(() => asked.length).toBe(1);                       // once the handle rests, the totals of the part shown
  const from = await page.locator("#eZFrom").textContent(), q = new URL(asked[0]).searchParams;
  expect(Date.parse(q.get("end")!) - Date.parse(q.get("start")!)).toBeLessThan(24 * 3600e3 * 0.51);   // half the 24 h period
  expect(from).toBeTruthy();
  const rep = page.locator("#eRepFold");
  if (await rep.isVisible()) await expect(rep).not.toHaveAttribute("open", "");                     // a report is folded by default
  expect(errors).toEqual([]);
});

test("History: the zoom slider shows part of the period in every chart; a period choice shows it whole again", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await open(page, "#power", "#eViews [data-view=history]");
  await expect(page.locator("#eChSrc")).toBeVisible();
  const span = () => page.evaluate(() => ["eChSoc", "eChSrc", "eChSpread"].map(id => { const o = (document.getElementById(id) as any)._map.opt; return o.t1 - o.t0; }));
  const whole = await span();
  const from = await page.locator("#eZFrom").textContent();
  await page.locator("#eZA").fill("500");
  await expect(page.locator("#eZFrom")).not.toHaveText(from || "");
  await expect.poll(async () => (await span()).map((s, i) => Math.round(s / whole[i] * 10) / 10)).toEqual([0.5, 0.5, 0.5]);
  await expect(page.locator("#eZReset")).toBeEnabled();
  await page.locator("#eZReset").click();
  await expect(page.locator("#eZA")).toHaveValue("0");
  await expect(page.locator("#eZReset")).toBeDisabled();
  await page.locator("#eZA").fill("500");
  await page.locator("#eRange [data-hours='24']").click();
  await expect(page.locator("#eZA")).toHaveValue("0");
  await page.mouse.wheel(0, 1500);     // the tabs, periods and slider stay at the top
  await expect.poll(() => page.locator("#eHistHead").evaluate(e => Math.round(e.getBoundingClientRect().top))).toBeLessThan(120);
  await expect(page.locator("#eHistHead #eViews")).toBeVisible();
  expect(errors).toEqual([]);
});

test("History: Energy in this period shows the flow as shares with kWh, and the batteries charged and discharged", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await open(page, "#power", "#eViews [data-view=history]");
  const svg = page.locator("#eContrib svg.sankey");
  await expect(svg).toBeVisible();
  await expect(svg).toContainText("Alternator");
  await expect(svg).toContainText(/\d+ % \(\d+\.\d\d kWh\)/);
  await expect(page.locator("#eContrib .bflow:not(.hint)")).toHaveCount(3);
  expect(errors).toEqual([]);
});

test("Energy settings: Save sends every setting (also the hidden BMS pop-up); each notification has its switch, priority and sound", async ({ page }) => {
  const posts: { url: string; body: any }[] = [];
  const errors = await setUp(page, { theme: "dark", posts });
  await open(page, "#power", "#eViews [data-view=settings]");
  await page.locator("#es-default_ac_limit").fill("9");
  await page.locator("#eSetSave").click();
  await expect.poll(() => posts.filter(p => p.url.endsWith("/api/settings")).length).toBe(1);
  const body = posts.find(p => p.url.endsWith("/api/settings"))!.body;
  expect(body.default_ac_limit).toBe(9);
  expect(body.bms_popup_seconds).toBeDefined();
  await expect(page.locator("#enpSave")).toBeDisabled();
  await page.locator("label:has(#enp-on-float)").click();
  await page.locator("#enp-snd-shore").selectOption("tugboat");
  await page.locator("#enpSave").click();
  await expect.poll(() => posts.find(p => p.url.endsWith("/api/notifications"))?.body).toEqual(
    { prefs: { float: { on: false, priority: 0, sound: "" }, shore: { on: true, priority: 0, sound: "tugboat" }, devices: { on: true, priority: 0, sound: "" }, battery: { on: true, priority: 1, sound: "" } } });
  await expect(page.locator("#toast")).toContainText("Notifications saved");      // the answer rebuilds the rows: choose after it
  await page.locator("#enp-pri-float").selectOption("-1");
  await page.locator("#eSet [data-ntest=float]").click();                         // a test with what the row shows
  await expect.poll(() => posts.find(p => p.url.endsWith("/api/notifications/test"))?.body).toEqual({ event: "float", sound: "", priority: -1 });
  expect(errors).toEqual([]);
});

test("History: hours without battery data are bridged (the charts run on), dimmed and marked 'no data'", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "power_api_history_chart-data__hours=24.json"), "utf8"));
  const body = JSON.parse(fx.body), t0 = Date.parse(body.cutoff), t1 = Date.parse(body.latest);
  const a = t0 + (t1 - t0) * .3, b = t0 + (t1 - t0) * .6;     // no BMS readings for 7 hours, as when Bluetooth got stuck (2026-12-06)
  body.bms = body.bms.filter((r: any) => { const t = Date.parse(r.captured_at); return t < a || t > b; });
  await page.route(/\/api\/history\/chart-data/, route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }));
  await open(page, "#power", "#eViews [data-view=history]");
  await expect(page.locator("#eChSoc")).toBeVisible();
  const got = await page.evaluate(() => ["eChSoc", "eChCur", "eChSpread"].map(id => { const o = (document.getElementById(id) as any)._map.opt;
    const bins = o.bins ? o.series.map((s: any) => s.pts.slice(1, -1).every((p: any) => p.v != null)) : [];
    return { gaps: o.gaps.map((g: number[]) => g.map(t => Math.round(t / 60e3))), bins }; }));
  for (const [i, g] of got.entries()) {
    expect(g.gaps.length).toBe(1);                                                        // one bridged stretch, about the hours removed
    expect(Math.abs(g.gaps[0][0] - a / 60e3)).toBeLessThan(40); expect(Math.abs(g.gaps[0][1] - b / 60e3)).toBeLessThan(40);
    if (i < 2) expect(g.bins.every(Boolean)).toBe(true);                                 // no empty bin left between the ends
  }
  expect(errors).toEqual([]);
});

test("History: a series without values (the Alpha Pro silent) leaves the others drawn to the end", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "power_api_history_chart-data__hours=24.json"), "utf8"));
  const body = JSON.parse(fx.body), t0 = Date.parse(body.cutoff), t1 = Date.parse(body.latest), from = t0 + (t1 - t0) * .7;
  for (const r of body.dashboard) if (Date.parse(r.captured_at) > from) { r.source_power[1] = null; r.load_power[4] = null; r.load_power[5] = null; }   // as on 2026-12-07
  await page.route(/\/api\/history\/chart-data/, route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }));
  await open(page, "#power", "#eViews [data-view=history]");
  await expect(page.locator("#eChSrc")).toBeVisible();
  const last = await page.evaluate(() => ["eChSrc", "eChLoad"].map(id => { const o = (document.getElementById(id) as any)._map.opt;
    return o.series.map((s: any) => s.pts[s.pts.length - 2].v != null); }));
  expect(last[0]).toEqual([true, false, true]);                  // Charger House and Solar to the end, Alternator not
  expect(last[1].filter(Boolean).length).toBe(4);                // four consumers to the end, Alt. field and Other DC not
  expect(await page.evaluate(() => (document.getElementById("eChSrc") as any)._map.opt.gaps.length)).toBe(0);   // not "no data"
  expect(errors).toEqual([]);
});

test("History: a series silent for hours in the middle (the Alpha Pro off) is not made up while the others were measured", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  const fx = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "power_api_history_chart-data__hours=24.json"), "utf8"));
  const body = JSON.parse(fx.body), t0 = Date.parse(body.cutoff), t1 = Date.parse(body.latest);
  const a = t0 + (t1 - t0) * .3, b = t0 + (t1 - t0) * .6;     // as on 2026-12-07 09:31-14:37
  for (const r of body.dashboard) { const t = Date.parse(r.captured_at); if (t > a && t < b) { r.source_power[1] = null; r.load_power[4] = null; r.load_power[5] = null; } }
  await page.route(/\/api\/history\/chart-data/, route => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) }));
  await open(page, "#power", "#eViews [data-view=history]");
  await expect(page.locator("#eChSrc")).toBeVisible();
  const got = await page.evaluate(() => ["eChSrc", "eChLoad"].map(id => { const o = (document.getElementById(id) as any)._map.opt, mid = o.bins.n >> 1;
    return { gaps: o.gaps.length, mid: o.series.map((s: any) => s.pts[mid].v != null) }; }));
  expect(got[0]).toEqual({ gaps: 0, mid: [true, false, true] });     // no "no data"; Alternator empty in the middle, not a slope
  expect(got[1].gaps).toBe(0);
  expect(got[1].mid.filter(Boolean).length).toBe(4);                 // Alt. field and Other DC empty there
  expect(errors).toEqual([]);
});

test("History: Cell voltages shows per battery a band from the lowest to the highest cell and the four cells; the database is on Settings", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await open(page, "#power", "#eViews [data-view=history]");
  await expect(page.locator("#eChCell3")).toBeVisible();
  const got = await page.evaluate(() => [1, 2, 3].map(b => { const o = (document.getElementById(`eChCell${b}`) as any)._map.opt;
    return { labels: o.series.map((s: any) => s.label), dashes: o.series.map((s: any) => s.dash.length), band: o.band.pts.length, fixed: o.fixed,
             inBand: o.band.pts.every((p: any) => p.lo <= p.hi), now: document.getElementById(`eChCell${b}Now`)!.textContent }; }));
  for (const g of got) {
    expect(g.labels).toEqual(["Cell 1", "Cell 2", "Cell 3", "Cell 4"]);
    expect(g.dashes).toEqual([0, 2, 2, 4]);                                 // a line pattern per cell
    expect(g.band).toBeGreaterThan(100); expect(g.inBand).toBe(true);
    expect(g.fixed).toEqual(got[0].fixed);                                   // one scale for the three batteries
    expect(g.now).toMatch(/^now \d\.\d{3}–\d\.\d{3} V · spread \d+ mV$/);
  }
  expect(await page.locator(".chartcard h3", { hasText: "Cell voltages" }).count()).toBe(1);     // one card for the three
  await expect(page.locator("#eHist #eHStatFold")).toHaveCount(0);
  await page.locator("#eViews [data-view=settings]").click();
  await expect(page.locator("#eSetDb #eHStatFold")).toBeVisible();
  await expect(page.locator("#eHStatFold")).not.toHaveAttribute("open");     // folded by default
  await page.locator("#eHStatFold summary").click();
  await expect(page.locator("#eHStat")).toContainText("Records");
  expect(errors).toEqual([]);
});

test("Cell voltages: a tap on a battery shows it alone in the card; the Float limit is a line, its moments are marked; the spread is in the tip", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await open(page, "#power", "#eViews [data-view=history]");
  await expect(page.locator("#eChCell2")).toBeVisible();
  const opt = (b: number) => page.evaluate(b => (document.getElementById(`eChCell${b}`) as any)._map.opt, b);
  const o2 = await opt(2);
  expect(o2.hline).toEqual({ v: 3.55, label: "Float 3.55 V" });                     // the Float limit set
  expect(o2.fixed[1]).toBeGreaterThanOrEqual(3.55);                                  // always inside the scale
  expect(o2.marks.length).toBe(1); expect(o2.marks[0].text).toBe("Float limit reached: cell 3.552 V");   // on Battery 2's chart only
  expect((await opt(1)).marks.length).toBe(0);
  await page.locator("[data-cellsolo=eChCell2]").click();
  await expect(page.locator("#eChCell1Sub")).toBeHidden(); await expect(page.locator("#eChCell3Sub")).toBeHidden();
  await expect(page.locator("[data-cellsolo=eChCell2]")).toHaveAttribute("aria-pressed", "true");
  expect(await page.locator("#eChCell2").evaluate(c => c.clientHeight)).toBe(190);  // the whole card for one battery
  const box = (await page.locator("#eChCell2").boundingBox())!;
  const x = box.x + box.width * .5; await page.mouse.move(x, box.y + box.height / 2);
  await expect(page.locator("#eChCell2").locator("xpath=..").locator(".charttip")).toContainText(/Spread \d+ mV/);
  await page.locator("[data-cellsolo=eChCell2]").click();
  await expect(page.locator("#eChCell1Sub")).toBeVisible();
  expect(await page.locator("#eChCell1").evaluate(c => c.clientHeight)).toBe(120);
  await expect(page.locator("#eCharts h3", { hasText: /^DC sources$/ })).toHaveCount(1);
  expect(errors).toEqual([]);
});

test("Settings: Generator mode has its own AC input limit (8 A), saved apart from the settings table", async ({ page }) => {
  const posts: Posted[] = [];
  const errors = await setUp(page, { theme: "dark", posts });
  await open(page, "#power", "#eViews [data-view=settings]");
  await expect(page.locator("#es-generator_ac_limit")).toHaveValue("8");
  await page.locator("#es-generator_ac_limit").fill("16"); await expect(page.locator("#eSetSave")).toBeDisabled();
  await page.locator("#es-generator_ac_limit").fill("6"); await page.locator("#eSetSave").click();
  await expect.poll(() => posts.find(p => p.url.endsWith("/api/mode-settings"))?.body).toEqual({ generator_ac_limit: 6 });
  expect(Object.keys(posts.find(p => p.url.endsWith("/api/settings"))!.body as object)).not.toContain("generator_ac_limit");
  expect(errors).toEqual([]);
});

test("Energy: a silent MasterBus device is shown above every view and marks the tile; Settings has its notification", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await page.route(/\/api\/power\/api\/masterbus-devices/, route => route.fulfill({ status: 200, contentType: "application/json",
    body: JSON.stringify({ devices: [{ address: "1B7CE1", name: "CMR Charge house", silent: false, silent_s: null }, { address: "329B8C", name: "APR Alpha Pro MB", silent: true, silent_s: 2400 }] }) }));
  await open(page, "#power", null);
  await expect(page.locator("#eSilent")).toContainText("MasterBus: APR Alpha Pro MB gives no answer for 40 min");
  await page.locator("#eViews [data-view=settings]").click();
  await expect(page.locator("#eSilent")).toBeVisible();
  await expect(page.locator("#eSet")).toContainText("MasterBus device silent / back");
  expect(errors).toEqual([]);
});

test("History: Alarms shows per battery its episodes, a lane coloured by alarm type, and the types", async ({ page }) => {
  const errors = await setUp(page, { theme: "dark" });
  await open(page, "#power", "#eViews [data-view=history]");
  const box = page.locator("#eAlarmBody");
  await expect(box.locator(".mini")).toHaveCount(3);
  await expect(box.locator(".mini").first()).toContainText("4 episodes");
  await expect(box.locator(".alane")).toHaveCount(3);
  await expect(box.locator(".alane").first().locator("i")).toHaveCount(4);
  await expect(box.locator(".alegend")).toContainText("Cell voltage high");
  await page.locator("#eZA").fill("500");     // zoomed: only what is in the part shown
  await expect(box.locator(".alane").first().locator("i")).toHaveCount(2);
  expect(errors).toEqual([]);
});
