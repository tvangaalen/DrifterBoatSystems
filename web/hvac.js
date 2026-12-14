// HVAC module: the heater's Tuya switch from the Tuya temperature sensor (mockup 4, the user's choice of 2026-12-08).
// The thermostat and its safety run on the HVAC server (modules/hvac); this page only shows them and sends the mode,
// the settings and the device keys.
import Drifter from "./core/app.js";

const D = Drifter, {$, esc, hm, num, dur, icon} = D;
const EV = {safety: ["Safety stop", "Sensor silent, too warm, maximum on time or the switch not answering"], frost: ["Frost guard on", "The heater switched on below the frost limit"]};
const MIN = ["min_off_s", "stale_s", "max_on_s", "rest_s", "on_hold_s"];       // kept in seconds, shown in minutes
const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
let view = "hvac", span = "today", hist = null, histT = 0, histSpan = "", logOpen = false, setDirty = false;
/** Energy use: its own period and history (kWh per hour or day) */
let espan = "today", ehist = null, ehistT = 0, ehistSpan = "";
/** @type {{day_from: string, night_from: string} | null} the Day and night sliders' times while moved and not yet saved */
let dn = null;
/** @type {{key: string, v: number, timer: number} | null} a target changed with − / + and not yet sent (sent 1.2 s after the last tap) */
let tgt = null;
/** @type {{p: string, timer: number} | null} the period picked with Day / Night (the user's choice of 2026-12-12); back to the clock's 60 s after the last tap */
let pick = null;
/** @type {{svg: SVGSVGElement, px: number} | null} the dial whose rim handle is being dragged */
let drag = null;
/** The period the dial, − and + are on: the one picked, else the one the clock is in. @param {any} s */
const per = s => pick ? pick.p : (s.decision || {}).period === "night" ? "night" : "day";
const toMin = (/** @type {string} */ x) => { const [h, mm] = x.split(":"); return +h * 60 + +mm; };
const toHm = (/** @type {number} */ v) => `${String(Math.floor(v / 60)).padStart(2, "0")}:${String(v % 60).padStart(2, "0")}`;

/** @param {any} s */
const fresh = s => s.sensor && s.sensor.read_at != null && s.now - s.sensor.read_at <= s.settings.stale_s;
/** @param {any} s */
const heating = s => s.switch && s.switch.on === true;

// ---- the dial (mockup 2 of 2026-12-08, after a Nest-style round thermostat): a dark face with a ring of ticks over 270°
// from 5 to 30 °C; only the ticks between the room and the target light up (orange while heating), the target is the long
// white tick and the large number, the room temperature small under it. Since 2026-12-12 (the user's choice of mockup 10 of
// 7 + 8 + 10): a light face in Light mode, a handle on the rim that drags the target, and the ticks near the target magnified
const LO = 5, HI = 30, STEP = 1 / 3;
/** @param {number} c */
const ang = c => (135 + Math.max(0, Math.min(1, (c - LO) / (HI - LO))) * 270) * Math.PI / 180;
/** @param {number} c @param {number} r1 @param {number} r2 @param {string} k */
const tick = (c, r1, r2, k) => { const a = ang(c), x = Math.cos(a), y = Math.sin(a);
  return `<line class="${k}" x1="${(100 + r1 * x).toFixed(1)}" y1="${(100 + r1 * y).toFixed(1)}" x2="${(100 + r2 * x).toFixed(1)}" y2="${(100 + r2 * y).toFixed(1)}"/>`; };
/** @param {any} s @param {number} px */
function dial(s, px) {
  const d = s.decision || {}, t = fresh(s) ? s.sensor.temp : null, p = per(s), clock = d.period === "night" ? "night" : "day", other = p !== clock;
  // the other period picked: its target, as set (also in Off: that is what Auto will use then)
  const tg = tgt && tgt.key === `${p}_c` ? tgt.v : other ? s.settings[`${p}_c`] : s.mode === "off" && !d.frost ? null : d.target ?? null;
  const stop = ["stale", "max_temp", "max_on"].includes(d.safety);
  const cls = !s.configured || t == null ? "none" : stop ? "stop" : heating(s) ? "heat" : s.mode === "off" ? "off" : "idle";
  const lo = t != null && tg != null ? Math.min(t, tg) : null, hi = t != null && tg != null ? Math.max(t, tg) : null;
  let ticks = "";
  for (let i = 0; i <= (HI - LO) / STEP + 1e-9; i++) {
    const c = LO + i * STEP, lit = lo != null && hi != null && c >= lo - 1e-9 && c <= hi + 1e-9;
    const k = tg == null ? 0 : Math.max(0, 1 - Math.abs(c - tg) / 2);       // the magnifier: longer ticks near the target
    ticks += tick(c, (lit ? 70 : 76) - k * (lit ? 10 : 14), 88, lit ? "k lit" : "k");
  }
  const kx = tg == null ? 0 : 100 + 86 * Math.cos(ang(tg)), ky = tg == null ? 0 : 100 + 86 * Math.sin(ang(tg));
  const knob = tg == null || !s.configured ? "" : `${drag ? `<circle class="dhalo" cx="${kx.toFixed(1)}" cy="${ky.toFixed(1)}" r="19"/>` : ""}<circle class="dknob" cx="${kx.toFixed(1)}" cy="${ky.toFixed(1)}" r="${drag ? 12 : 10}"/>`;
  const top = other ? `${p} set to` : !s.configured ? "not set up" : t == null ? "no reading" : stop ? "safety stop" : d.hold === "shore" ? "no shore power" : d.frost ? "frost guard" : heating(s) ? "heating" : s.mode === "off" ? "off" : "set to";
  const big = tg == null ? "–" : Number.isInteger(tg) ? String(tg) : num(tg, 1);
  return `<svg class="dial ${cls}${knob ? " tctl" : ""}" viewBox="0 0 200 200"${knob ? ` data-hdial="${px}"` : ""} style="width:${px}px;height:${px}px" role="img" aria-label="${esc(`${top}${tg != null ? ` ${num(tg, 1)} °C` : ""}${t != null ? `, now ${num(t, 1)} °C` : ""}`)}">
    <circle class="face" cx="100" cy="100" r="96"/><circle class="rim" cx="100" cy="100" r="97"/>${ticks}${tg != null ? tick(tg, 58, 90, "tgt") : ""}
    <text class="top" x="100" y="74">${top}</text><text class="big" x="100" y="${big.length > 2 ? 124 : 128}"${big.length > 2 ? ' style="font-size:44px"' : ""}>${big}</text>
    <text class="now" x="100" y="152">${t != null ? `now ${num(t, 1)}°` : ""}</text>${t != null && s.sensor.humidity != null ? `<text class="hum" x="100" y="172">humidity ${num(s.sensor.humidity, 0)}%</text>` : ""}${knob}</svg>`;
}
/** @param {any} s @param {string} cls */
const modeButtons = (s, cls) => `<div class="seg hmode ${cls}" role="group" aria-label="Heater mode">${["off", "auto", "on"].map(k =>
  `<button type="button" class="${cls.includes("intile") ? "tctl" : ""}" data-hmode="${k}" aria-pressed="${s.mode === k}">${k === "off" ? "Off" : k === "auto" ? "Auto" : "On"}</button>`).join("")}</div>`;

/** Day / Night left of the dial (the user's choice of 2026-12-12): which target − and + change; it follows the clock until tapped. @param {any} s */
const perButtons = s => `<div class="seg hmode vert" role="group" aria-label="Day or night temperature">${[["day", "sun", "Day"], ["night", "moon", "Night"]].map(([k, ic, t]) =>
  `<button type="button" class="tctl" data-hper="${k}" aria-pressed="${per(s) === k}">${icon(ic)}<span>${t}</span></button>`).join("")}</div>`;

// ---- safety chips: anything red holds the switch OFF (the server decides; this only shows it); [class, text, the device's error]
/** @param {any} s */
function chips(s) {
  const st = s.settings, d = s.decision || {}, out = [];
  if (!s.configured) return [["warn", "Devices not set up"]];
  out.push(fresh(s) ? ["ok", `Sensor ${dur(s.now - s.sensor.read_at)} ago`] : ["bad", s.sensor.read_at ? `Sensor silent ${dur(s.now - s.sensor.read_at)}` : "No sensor reading", s.sensor.error]);
  out.push(!s.switch.error ? ["ok", "Switch answers"] : s.switch.no_power ? ["warn", "Switch has no power (no shore power, inverter off)", s.switch.error]
    : ["bad", "Switch not answering", s.switch.error]);
  out.push(s.rest_until ? ["warn", `Resting until ${hm(s.rest_until)}`] : [d.safety === "max_on" ? "bad" : "ok", `On ${Math.round((s.on_for_s || 0) / 60)} / ${Math.round(st.max_on_s / 60)} min`]);
  out.push([d.safety === "max_temp" ? "bad" : "ok", `Max ${num(st.max_c, 0)} °C`]);
  if (st.shore_only) out.push(s.shore && s.shore.connected === true ? ["ok", "Shore power"] : ["warn", s.shore && s.shore.connected === false ? "No shore power: held off" : "Shore power unknown: held off"]);
  out.push(st.frost_on ? [d.frost ? "warn" : "ok", `Frost guard ${num(st.frost_c, 0)} °C`] : ["warn", "Frost guard off"]);
  return out;
}
/** @param {any} s */
const safeOk = s => s.configured && chips(s).every(c => c[0] === "ok");

const m = {
  id: "hvac", title: "Heater", short: "Heater", icon: "temp", every: 5000, background: 30000,
  async load() {
    m.state.data = await D.api("hvac", "/api/status");
    if (D.visibleIs("hvac") && view === "hvac" && (histSpan !== span || Date.now() - histT > 30000)) {
      try { hist = await D.api("hvac", `/api/history?range=${span}`); histT = Date.now(); histSpan = span; } catch (e) {}
    }
    if (D.visibleIs("hvac") && view === "hvac" && (ehistSpan !== espan || Date.now() - ehistT > 30000)) {
      try { ehist = await D.api("hvac", `/api/history?range=${espan}`); ehistT = Date.now(); ehistSpan = espan; } catch (e) {}
    }
  },
  badge() {
    const s = m.state.data; if (!s) return null;
    if (!s.configured) return "warn";
    const d = s.decision || {};
    return ["stale", "max_temp", "max_on"].includes(d.safety) || (s.switch.error && !s.switch.no_power) ? "bad" : null;
  },
  /** The safety state in the tile's header, like Energy's Float badge: "Safety OK" or the first thing that holds it off. */
  tag() {
    const s = m.state.data; if (!s || !s.configured) return "";
    const bad = chips(s).find(c => c[0] !== "ok");
    return bad ? `<span class="badge tag ${bad[0]}" title="${esc(bad[2] ? `${bad[1]}: ${bad[2]}` : bad[1])}">${esc(bad[1])}</span>` : `<span class="badge tag ok">Safety OK</span>`;
  },
  enter() { view = "hvac"; },
  tile() {
    const s = m.state.data; if (!s) return `<div class="line">${esc(m.state.err.message)}</div>`;
    if (!drag || !lastTile) lastTile = thermo(s);
    return lastTile;
  },
  mount(el) {
    el.innerHTML = `<div id="hDown"></div>
      <div class="u-m-4-0-14 u-maxw-460 seg" id="hViews"><button type="button" data-hview="hvac">Heater</button><button type="button" data-hview="settings">Settings</button></div>
      <div id="hBody"></div>`;
    el.addEventListener("click", onClick);
    el.addEventListener("input", e => { const t = /** @type {Element} */ (e.target);
      if (t.closest("#hSet")) { setDirty = true; validate(); }
      if (t.closest("#hDN")) dnMoved(); });
    el.addEventListener("submit", e => { e.preventDefault(); const f = /** @type {HTMLFormElement} */ (e.target);
      if (f.id === "hSet") saveSettings(); else if (f.dataset.dev) saveDevice(f.dataset.dev); });
    el.addEventListener("toggle", e => { if (/** @type {Element} */ (e.target).id === "hLogFold") logOpen = /** @type {HTMLDetailsElement} */ (e.target).open; }, true);
  },
  render() {
    $("hDown").innerHTML = m.state.err ? D.downCard(m) + '<div class="u-h-12"></div>' : "";
    document.querySelectorAll("#hViews button").forEach(b => b.setAttribute("aria-pressed", String(/** @type {HTMLElement} */ (b).dataset.hview === view)));
    const s = m.state.data; if (!s) { $("hBody").innerHTML = m.state.err ? "" : `<div class="empty">Loading…</div>`; return; }
    if (view === "settings") {                       // forms: built once, never rebuilt under the user's hands
      if (!$("hSet")) $("hBody").innerHTML = setView(s);
      devStatus(s); return;
    }
    // a poll never rebuilds the page while a Day and night slider is held or moved and not saved
    const a = document.activeElement;
    if ($("hDN") && (dn || (a && a.closest("#hDN")))) return;
    if (drag) return;                                // nor while the dial's handle is dragged
    $("hBody").innerHTML = mainView(s);
  },
};

// ------------------------------------------------------------------ HVAC view
/** @param {any} s */
function mainView(s) {
  const d = s.decision || {};
  return `<div class="grid g2l"><div class="stack">
    <div class="card pad"><div class="hhd"><b>${icon("temp")} Heater</b>${m.tag()}</div>${thermo(s)}</div>
    <div class="card pad" id="hEnergy">${energy(s)}</div>
    <div class="card pad" id="hDN"><div class="hhd"><b>Day and night</b><span class="muted">now: ${esc(d.period || "–")}</span></div>${dnBar(s.settings)}
      <div class="btns eq hmt" id="hDNbtns" hidden><button type="button" class="btn sec" id="hDNcancel">Cancel</button><button type="button" class="btn" id="hDNsave">Save times</button></div></div>
    <div class="card pad"><div class="hhd"><b>Temperature</b><span class="muted">${hist && hist.range === span ? `${dur(hist.on_s)} · ${hist.switch_ons} time${hist.switch_ons === 1 ? "" : "s"}` : ""}</span></div>
      ${chart(s.settings)}<div class="seg hmt" id="hSpan">${[["today", "Today"], ["yesterday", "Yesterday"], ["week", "7 days"]].map(([k, t]) => `<button type="button" data-hspan="${k}" aria-pressed="${span === k}">${t}</button>`).join("")}</div></div>
  </div><div class="stack">
    <div class="card pad"><div class="hhd"><b>${icon("guard")} Safety</b>${safeOk(s) ? '<span class="badge ok">All OK</span>' : '<span class="badge bad">Check</span>'}</div>
      <div class="hchips">${chips(s).map(([c, t, why]) => `<span class="chip ${c}">${esc(why ? `${t}: ${why}` : t)}</span>`).join("")}</div>
      <div class="hint hmt">Anything red: the switch is held OFF and a push is sent.</div></div>
    <details class="secfold" id="hLogFold" ${logOpen ? "open" : ""}><summary><h2 class="sec">Log<span class="r">${s.log.length} ${icon("chev", "i chev")}</span></h2></summary>
      <div class="card"><div class="log">${logRows(s.log)}</div></div></details>
  </div></div>`;
}
/** Day and night on one 24-hour bar with a handle per start time (the user's choice of 2026-12-12, mockup 2: a sun for Day from,
 * a moon for Night from, the time above each): two range inputs over the bar (15 min steps), drawn by `dnVis`. @param {any} st */
function dnBar(st) {
  const inp = (/** @type {string} */ k, /** @type {string} */ label) => `<input type="range" id="hdn_${k}" data-dn="${k}" min="0" max="1440" step="15" value="${toMin(st[k])}" aria-label="${label}">`;
  return `<div class="hdnbar no-swipe"><div id="hDNvis">${dnVis(st)}</div>${inp("day_from", "Day from")}${inp("night_from", "Night from")}
    <div class="hdnax">${[0, 6, 12, 18, 24].map(h => `<span style="left:${dnX(h * 60)}">${String(h).padStart(2, "0")}</span>`).join("")}</div></div>`;
}
/** Where minute `mm` is on the bar: the thumbs' centres run from 18 px to the width − 18 px. @param {number} mm */
const dnX = mm => `calc(18px + (100% - 36px) * ${(mm / 1440).toFixed(5)})`;
/** The bar (night blue, day warm), the handles and their times. @param {any} st */
function dnVis(st) {
  const a = toMin(st.day_from), b = toMin(st.night_from), pc = (/** @type {number} */ x) => (x / 14.4).toFixed(3);
  const day = a < b ? [[a, b]] : [[a, 1440], [0, b]];
  return `<div class="hdnbg">${day.filter(([x, y]) => y > x).map(([x, y]) => `<i style="left:${pc(x)}%;width:${pc(y - x)}%"></i>`).join("")}</div>
    ${[["day_from", a, "sun"], ["night_from", b, "moon"]].map(([k, v, ic]) => `<b class="num hdnt" id="hdn_${k}_t" style="left:${dnX(+v)}">${esc(toHm(+v))}</b>
    <span class="hknob ${k === "day_from" ? "d" : "n"}" style="left:${dnX(+v)}">${icon(String(ic))}</span>`).join("")}`;
}
/** The thermostat, the same on the Overview tile and the page (the user's choice of 2026-12-12; compact since 2026-12-09): the state
 * centred on top, Day / Night on the left, the dial with − and +, the mode buttons under each other on the right; its controls
 * are `tctl`, above the tile's link. @param {any} s */
const TILE_PX = 170;
let lastTile = "";
function thermo(s) {
  const d = s.decision || {};
  const state = `<div class="hstate htop ${heating(s) ? "warnc" : ""}">${s.switch.on == null ? "Switch state unknown" : heating(s) ? `Heating${s.on_for_s ? ` for ${dur(s.on_for_s)}` : ""}` : "Heater off"}${d.reason ? ` · ${esc(d.reason)}` : ""}</div>`;
  return `<div class="hmain htile">${state}<div class="hrow">${perButtons(s)}<div class="hdialw">${stepBtn(s, -1)}${dial(s, TILE_PX)}${stepBtn(s, 1)}</div>${modeButtons(s, "intile vert")}</div></div>`;
}
/** Draw every thermostat again (tile and page) after a tap on − / + or Day / Night. */
const redraw = () => { const s = m.state.data; if (s) document.querySelectorAll(".hmain.htile").forEach(el => { el.outerHTML = thermo(s); }); };
/** − or + beside the dial (the user's choice of 2026-12-09, mockup 2): 0.5 °C on the target of the period now (day or night).
 * @param {any} s @param {number} dir */
function stepBtn(s, dir) {
  const p = per(s);
  return `<button type="button" class="btn sec hstep tctl" data-hstep="${dir}" aria-label="${dir < 0 ? "Lower" : "Raise"} the ${p} temperature">${dir < 0 ? "−" : "+"}</button>`;
}
/** A − / + tap: the dial shows the new target at once; it is sent 1.2 s after the last tap, so a few taps are one save. @param {number} dir */
function stepTarget(dir) {
  const s = m.state.data; if (!s) return;
  const st = s.settings, key = `${per(s)}_c`;
  if (pick) keepPick();
  const cur = tgt && tgt.key === key ? tgt.v : st[key], v = Math.round((cur + dir * 0.5) * 2) / 2;
  if (v > hiLimit(st)) { D.toast(`Not above ${num(st.max_c - st.hysteresis_c - 0.5, 1)} °C: the safety limit is ${num(st.max_c, 0)} °C`, true); return; }
  if (v < loLimit(st)) { D.toast(`Not below ${num(Math.max(5, st.frost_c + st.hysteresis_c + 0.5), 1)} °C: the frost guard is ${num(st.frost_c, 0)} °C`, true); return; }
  if (tgt) clearTimeout(tgt.timer);
  tgt = {key, v, timer: window.setTimeout(sendTarget, 1200)};
  redraw();
}
/** The highest and lowest target the server accepts (the safety limit and the frost guard, each with the switch band). @param {any} st */
const hiLimit = st => Math.ceil((st.max_c - st.hysteresis_c) * 2) / 2 - 0.5;
/** @param {any} st */
const loLimit = st => Math.max(5, Math.floor((st.frost_c + st.hysteresis_c) * 2) / 2 + 0.5);
/** The target where the pointer is on the dial's 270° arc, in 0.5 °C, within the limits. @param {MouseEvent} e @param {Element} svg @param {any} st */
function dialAt(e, svg, st) {
  const r = svg.getBoundingClientRect(), x = e.clientX - (r.left + r.width / 2), y = e.clientY - (r.top + r.height / 2);
  let rel = ((Math.atan2(y, x) * 180 / Math.PI - 135) % 360 + 360) % 360;
  if (rel > 270) rel = rel > 315 ? 0 : 270;
  return Math.min(hiLimit(st), Math.max(loLimit(st), Math.round((LO + rel / 270 * (HI - LO)) * 2) / 2));
}
/** Set the target being dragged (sent 1.2 s after the handle is let go) and draw the dial again in place. @param {number} v */
function dragTo(v) {
  const s = m.state.data; if (!s || !drag) return;
  const key = `${per(s)}_c`;
  if (tgt) clearTimeout(tgt.timer);
  tgt = {key, v, timer: 0};
  const t = document.createElement("template"); t.innerHTML = dial(s, drag.px);
  const n = t.content.firstElementChild; if (n) { drag.svg.innerHTML = n.innerHTML; drag.svg.setAttribute("aria-label", n.getAttribute("aria-label") || ""); }
}
/** Day or Night picked: − and + change that target; back to the clock's period 60 s after the last tap. @param {string} [p] */
function keepPick(p) {
  if (pick) clearTimeout(pick.timer);
  pick = {p: p || (pick && pick.p) || "day", timer: window.setTimeout(() => { pick = null; redraw(); }, 60000)};
}
async function sendTarget() {
  if (!tgt) return;
  const {key, v} = tgt;
  try { await D.api("hvac", "/api/settings", {[key]: v}); D.toast(`${key === "night_c" ? "Night" : "Day"} temperature ${num(v, 1)} °C`); }
  catch (e) { D.toast(/** @type {Error} */ (e).message, true); }
  if (tgt && tgt.key === key && tgt.v === v) tgt = null;
  D.poll(m, true);
}
/** A handle moved: the bar and the time follow at once; Save sends both times. */
function dnMoved() {
  const s = m.state.data; if (!s) return;
  const val = (/** @type {string} */ k) => toHm(Math.min(1425, +(/** @type {HTMLInputElement} */ ($(`hdn_${k}`)).value)));   // 24:00 is 23:45
  dn = {day_from: val("day_from"), night_from: val("night_from")};
  if (dn.day_from === s.settings.day_from && dn.night_from === s.settings.night_from) dn = null;
  const cur = {...s.settings, ...(dn || {})};
  $("hDNvis").innerHTML = dnVis(cur);
  $("hDNbtns").hidden = !dn;
  const same = cur.day_from === cur.night_from, save = /** @type {HTMLButtonElement} */ ($("hDNsave"));
  save.disabled = same; save.title = same ? "Day and night must start at different times" : "";
}
async function saveDN() {
  if (!dn) return;
  const body = {...dn};
  try { await D.run(m, $("hDNsave"), () => D.api("hvac", "/api/settings", body), "Times saved"); dn = null; } catch (e) { return; }
  /** @type {HTMLElement} */ (document.activeElement)?.blur?.(); m.render();
}
/** Is local minute `mm` in the day period? @param {any} st @param {number} mm */
const isDay = (st, mm) => { const a = toMin(st.day_from), b = toMin(st.night_from); return a < b ? mm >= a && mm < b : mm >= a || mm < b; };
/** A smooth path through the points (a cubic per step with level handles: no overshoot past a sample). @param {number[][]} p */
const smooth = p => p.map((q, i) => i ? ` C${((p[i - 1][0] + q[0]) / 2).toFixed(1)},${p[i - 1][1].toFixed(1)} ${((p[i - 1][0] + q[0]) / 2).toFixed(1)},${q[1].toFixed(1)} ${q[0].toFixed(1)},${q[1].toFixed(1)}` : `M${q[0].toFixed(1)},${q[1].toFixed(1)}`).join("");
/** The Temperature chart (the user's choice of 2026-12-12, mockup 5): two panels on one time axis. Above, the cabin temperature
 * as a smooth line over a faint area with the switch band (target ± hysteresis, from the current day/night settings) shaded;
 * between them a ribbon where the heater was on (`on` from `/api/history`); below, humidity small on its own scale. A gap in
 * the samples is bridged (interpolated, the user's choice of 2026-12-09). @param {any} st */
function chart(st) {
  const W = 400, H = 210, L = 30, R = 30, T = 8, B1 = 128, RB = 136, H0 = 150, H1 = 188;
  if (!hist || hist.range !== span) return `<svg class="hchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Temperature"></svg><div class="legend"><span>&nbsp;</span></div>`;
  const t0 = hist.start, t1 = hist.start + hist.step * hist.minutes.length, hy = st.hysteresis_c;
  /** @type {number[][]} */ const temps = hist.temps.filter((/** @type {number[]} */ x) => x[1] != null);
  /** @type {[number, number, number][]} */ const band = [];
  for (let t = t0; t <= Math.min(t1, s0now()); t += 900) { const d = new Date(t * 1000), c = isDay(st, d.getHours() * 60 + d.getMinutes()) ? st.day_c : st.night_c; band.push([t, c - hy, c + hy]); }
  const vals = [...temps.map(x => x[1]), ...band.flatMap(b => [b[1], b[2]])];
  let lo = Math.floor(Math.min(...vals, 99) - 0.5), hi = Math.ceil(Math.max(...vals, -99) + 0.5);
  if (!isFinite(lo) || !isFinite(hi) || hi - lo < 4) { const mid = isFinite(lo) && isFinite(hi) ? (lo + hi) / 2 : st.day_c; lo = Math.floor(mid - 2); hi = lo + 4; }
  const hum = temps.filter(x => x[2] != null).map(x => x[2]);
  const hlo = Math.max(0, Math.floor((Math.min(...hum, 100) - 2) / 10) * 10), hhi = Math.min(100, Math.max(hlo + 10, Math.ceil((Math.max(...hum, 0) + 2) / 10) * 10));
  const X = (/** @type {number} */ t) => L + (W - L - R) * (t - t0) / (t1 - t0), Y = (/** @type {number} */ v) => T + (B1 - T) * (1 - (v - lo) / (hi - lo));
  const YH = (/** @type {number} */ v) => H0 + (H1 - H0) * (1 - (v - hlo) / Math.max(1, hhi - hlo));
  const every = span === "week" ? 3 : 1;                         // a week: every 15 min is plenty for the line
  const pts = temps.filter((_, i) => !(i % every) || i === temps.length - 1);   // one run: a gap in the samples is bridged
  const line = pts.length > 1 ? smooth(pts.map(x => [X(x[0]), Y(x[1])])) : "";
  const area = line ? `${line} L${X(pts[pts.length - 1][0]).toFixed(1)},${B1} L${X(pts[0][0]).toFixed(1)},${B1} Z` : "";
  const hp = pts.filter(x => x[2] != null), hline = hp.length > 1 ? smooth(hp.map(x => [X(x[0]), YH(x[2])])) : "";
  const bandP = band.length > 1 ? `M${band.map(b => `${X(b[0]).toFixed(1)},${Y(b[2]).toFixed(1)}`).join(" L")} L${band.slice().reverse().map(b => `${X(b[0]).toFixed(1)},${Y(b[1]).toFixed(1)}`).join(" L")} Z` : "";
  const on = /** @type {number[][]} */ (hist.on || []);
  const step = hi - lo > 8 ? 2 : 1; let grid = "";
  for (let v = lo; v <= hi; v += step) grid += `<line class="g" x1="${L}" x2="${W - R}" y1="${Y(v).toFixed(1)}" y2="${Y(v).toFixed(1)}"/><text x="${L - 4}" y="${(Y(v) + 4).toFixed(1)}" text-anchor="end">${v}°</text>`;
  if (hum.length) [hlo, hhi].forEach(v => { grid += `<line class="g" x1="${L}" x2="${W - R}" y1="${YH(v).toFixed(1)}" y2="${YH(v).toFixed(1)}"/><text class="hu" x="${W - R + 4}" y="${(YH(v) + 4).toFixed(1)}">${v}%</text>`; });
  const ticks = span === "week" ? hist.minutes.map((/** @type {number} */ _, /** @type {number} */ i) => `<text x="${X(t0 + (i + 0.5) * 86400).toFixed(1)}" y="${H - 5}" text-anchor="middle">${WD[new Date((t0 + i * 86400) * 1000).getDay()]}</text>`).join("")
    : [0, 6, 12, 18, 24].map(hh => `<text x="${X(t0 + hh * 3600).toFixed(1)}" y="${H - 5}" text-anchor="middle">${String(hh).padStart(2, "0")}</text>`).join("");
  return `<svg class="hchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Temperature, heater on times, switch band and humidity">
    ${grid}${ticks}${bandP ? `<path class="tb" d="${bandP}"/>` : ""}${area ? `<path class="ta" d="${area}"/>` : ""}${line ? `<path class="tl" d="${line}"/>` : ""}
    <rect class="trib" x="${L}" y="${RB}" width="${W - L - R}" height="6" rx="3"/>${on.map(([a, b]) => `<rect class="ton" x="${X(Math.max(a, t0)).toFixed(1)}" y="${RB}" width="${Math.max(3, X(Math.min(b, t1)) - X(Math.max(a, t0))).toFixed(1)}" height="6" rx="3"/>`).join("")}
    ${hline ? `<path class="th" d="${hline}"/>` : ""}
    ${temps.length ? "" : `<text x="${W / 2}" y="${B1 / 2}" text-anchor="middle">No temperatures in this period</text>`}</svg>
    <div class="legend hleg"><span><i class="tl"></i>Temperature</span><span><i class="ton"></i>Heater on</span><span><i class="tb"></i>Switch band</span>${hum.length ? `<span><i class="th"></i>Humidity</span>` : ""}</div>`;
}
/** Energy use (the user's choice of mockup 1, 2026-12-12): the switch's power now, large, with its voltage and current; kWh
 * today, yesterday and the last 7 days; then kWh per hour (Today, Yesterday) or per day (7 days) as bars. The server adds the
 * power up (Wh per hour); the page only draws it. @param {any} s */
function energy(s) {
  const sw = s.switch || {}, e = s.energy || {}, on = sw.on === true, kwh = (/** @type {number} */ v) => `${num(v, 2)}<small>kWh</small>`;
  const sub = [sw.voltage_v != null ? `${num(sw.voltage_v, 1)} V` : "", sw.current_a != null ? `${num(sw.current_a, 1)} A` : ""].filter(Boolean).join(" · ");
  const tot = ehist && ehist.range === espan ? ehist.kwh.reduce((/** @type {number} */ a, /** @type {number} */ b) => a + b, 0) : null;
  return `<div class="hhd"><b>${icon("plug")} Energy use</b><span class="badge ${on ? "warn" : ""}">${sw.on == null ? "Unknown" : on ? "On" : "Off"}</span></div>
    <div class="hepow"><span class="num">${sw.power_w == null ? "–" : num(sw.power_w, 0)}</span><small>W</small></div><div class="muted">${sub || "&nbsp;"}</div>
    <div class="stats hest"><div class="stat"><div class="l">Today</div><div class="n num">${kwh(e.today_kwh)}</div></div>
      <div class="stat"><div class="l">Yesterday</div><div class="n num">${kwh(e.yesterday_kwh)}</div></div><div class="stat"><div class="l">7 days</div><div class="n num">${kwh(e.week_kwh)}</div></div></div>
    <div class="muted">${tot == null ? "&nbsp;" : `kWh per ${espan === "week" ? "day" : "hour"} · ${espan === "today" ? "today" : espan === "yesterday" ? "yesterday" : "7 days"} ${num(tot, 2)} kWh`}</div>
    ${bars()}<div class="seg hmt" id="hESpan">${[["today", "Today"], ["yesterday", "Yesterday"], ["week", "7 days"]].map(([k, t]) => `<button type="button" data-hespan="${k}" aria-pressed="${espan === k}">${t}</button>`).join("")}</div>`;
}
/** kWh per hour or per day as bars; today only up to the hour now, the week with today highlighted. */
function bars() {
  const W = 400, H = 120, L = 34, R = 6, T = 8, B = 100;
  if (!ehist || ehist.range !== espan) return `<svg class="hchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Energy use"></svg>`;
  const v = /** @type {number[]} */ (ehist.kwh), n = v.length, week = espan === "week", nowT = s0now();
  const max = Math.max(0.5, ...v) * 1.1, step = [0.25, 0.5, 1, 2, 5, 10].find(x => max / x <= 5) || 20, dec = step < 0.5 ? 2 : step < 1 ? 1 : 0;
  const Y = (/** @type {number} */ x) => T + (B - T) * (1 - x / max), bw = (W - L - R) / n;
  let g = "";
  for (let x = 0; x <= max + 1e-9; x += step) g += `<line class="g" x1="${L}" x2="${W - R}" y1="${Y(x).toFixed(1)}" y2="${Y(x).toFixed(1)}"/><text x="${L - 4}" y="${(Y(x) + 4).toFixed(1)}" text-anchor="end">${num(x, dec)}</text>`;
  const b = v.map((k, i) => { const t = ehist.start + i * ehist.step; if (t > nowT || !k) return "";
    return `<rect class="hebar${week && i !== n - 1 ? " dim" : ""}" x="${(L + i * bw + bw * 0.15).toFixed(1)}" y="${Y(k).toFixed(1)}" width="${(bw * 0.7).toFixed(1)}" height="${Math.max(1, B - Y(k)).toFixed(1)}" rx="2"><title>${week ? WD[new Date(t * 1000).getDay()] : hm(t)} ${num(k, 2)} kWh</title></rect>`; }).join("");
  const lab = v.map((_, i) => week ? WD[new Date((ehist.start + i * 86400) * 1000).getDay()] : i % 6 ? "" : String(i).padStart(2, "0"))
    .map((t, i) => t ? `<text x="${(L + (i + 0.5) * bw).toFixed(1)}" y="${H - 5}" text-anchor="middle">${t}</text>` : "").join("");
  return `<svg class="hchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Energy use in kWh per ${week ? "day" : "hour"}">${g}${b}${lab}</svg>`;
}
const s0now = () => (m.state.data && m.state.data.now) || Date.now() / 1000;
/** @param {[number, string][]} log */
function logRows(log) {
  let last = "", html = "";
  for (const [t, text] of log) {
    const day = D.day(t * 1000);
    if (day !== last) { last = day; html += `<div class="day">${esc(day)}</div>`; }
    const cls = /^(Safety|Switch .*(failed|not))/.test(text) ? "bad" : /^On/.test(text) ? "warn" : "";
    html += `<div class="${cls}"><time>${hm(t)}</time><span class="msg">${esc(text)}</span></div>`;
  }
  return html || `<div class="empty">Nothing logged yet</div>`;
}

// ------------------------------------------------------------------ Settings
/** @param {string} id @param {string} title @param {string} hint @param {string} unit @param {any} v @param {number[]} lim @param {number} step */
const numRow = (id, title, hint, unit, v, lim, step) => `<div class="row"><div class="k"><b>${title}</b>${hint ? `<small>${hint}</small>` : ""}</div>
  <label class="numf"><input class="field" type="number" inputmode="decimal" id="hs_${id}" value="${v}" min="${lim[0]}" max="${lim[1]}" step="${step}" required><span class="u">${unit}</span></label></div>`;
/** @param {string} id @param {string} title @param {string} v */
const timeRow = (id, title, v) => `<div class="row"><div class="k"><b>${title}</b><small>24-hour, like 07:00</small></div>
  <label class="numf"><input class="field" type="text" inputmode="numeric" id="hs_${id}" value="${esc(v)}" pattern="([01][0-9]|2[0-3]):[0-5][0-9]" required><span class="u"></span></label></div>`;
/** @param {any} s */
function setView(s) {
  const st = s.settings, L = s.limits, mn = (/** @type {string} */ k) => [L[k][0] / 60, L[k][1] / 60];
  setDirty = false;
  return `<div class="grid g2l"><div class="stack">
    <form class="card" id="hSet" novalidate><div class="rows">
      <div class="row"><b>Thermostat</b></div>
      ${timeRow("day_from", "Day from", st.day_from)}${numRow("day_c", "Day temperature", "", "°C", st.day_c, L.day_c, 0.5)}
      ${timeRow("night_from", "Night from", st.night_from)}${numRow("night_c", "Night temperature", "", "°C", st.night_c, L.night_c, 0.5)}
      ${numRow("hysteresis_c", "Switch band", "On this much below the target, off this much above", "± °C", st.hysteresis_c, L.hysteresis_c, 0.1)}
      ${numRow("min_off_s", "Minimum off time", "Never on again sooner after switching off", "min", st.min_off_s / 60, mn("min_off_s"), 1)}
      ${numRow("on_hold_s", "On lasts", "The On button, then back to Auto", "min", st.on_hold_s / 60, mn("on_hold_s"), 5)}
      <div class="row"><b>Safety</b></div>
      <div class="row"><div class="k"><b>Shore power only</b><small>The heater only runs while shore power is connected: never on the inverter (also not the frost guard)</small></div>${D.sw("hs_shore_only", st.shore_only, 'aria-label="Shore power only on or off"')}</div>
      ${numRow("stale_s", "Sensor older than", "No fresh reading this long: switch off", "min", st.stale_s / 60, mn("stale_s"), 1)}
      ${numRow("max_on_s", "Maximum on time", "Then a rest", "min", st.max_on_s / 60, mn("max_on_s"), 5)}
      ${numRow("rest_s", "Rest", "Off after the maximum on time", "min", st.rest_s / 60, mn("rest_s"), 1)}
      ${numRow("max_c", "Never above", "", "°C", st.max_c, L.max_c, 0.5)}
      <div class="row"><div class="k"><b>Frost guard</b><small>On below this temperature, also in Off</small></div>${D.sw("hs_frost_on", st.frost_on, 'aria-label="Frost guard on or off"')}</div>
      ${numRow("frost_c", "Frost guard below", "", "°C", st.frost_c, L.frost_c, 0.5)}
      <div class="row"><b>Notifications</b></div>
      ${D.notifyRows("hn-", EV, s.notify, {test: true, max: 1})}
      <div class="row"><span class="hint" id="hSetMsg"></span><button class="btn" id="hSave" type="submit" disabled>Save</button></div>
    </div></form>
  </div><div class="stack">
    ${devForm(s, "switch", "Switch")}${devForm(s, "sensor", "Temperature sensor")}
    <p class="hint">The device id and local key come from the Tuya IoT platform (or <code>python -m tinytuya wizard</code>). The keys are typed hidden and
      kept on the boat PC only; this page shows their last 4 characters. Both devices are reached on the boat's network, never through the Tuya cloud.</p>
  </div></div>`;
}
/** @param {any} s @param {string} n @param {string} title */
function devForm(s, n, title) {
  const d = s.devices[n], f = (/** @type {string} */ k, /** @type {string} */ label, /** @type {string} */ input) => `<div class="row"><div class="k"><b>${label}</b></div>${input}</div>`;
  const txt = (/** @type {string} */ k, /** @type {string} */ v, /** @type {string} */ extra = "") => `<input class="field hdevf" type="text" id="hd_${n}_${k}" value="${esc(v)}" ${extra}>`;
  const sel = (/** @type {string} */ k, /** @type {any[]} */ opts, /** @type {any} */ v) => `<select class="field hdevf" id="hd_${n}_${k}">${opts.map(o => `<option value="${o}" ${String(o) === String(v) ? "selected" : ""}>${o}</option>`).join("")}</select>`;
  return `<form class="card" data-dev="${n}" novalidate><div class="rows">
    <div class="row"><b>${title}</b><span id="hdst_${n}"></span></div>
    ${f("ip", "IP address", txt("ip", d.ip, 'inputmode="decimal"'))}
    ${f("id", "Device id", txt("id", d.id, 'autocomplete="off" spellcheck="false"'))}
    ${f("key", "Local key", `<input class="field hdevf" type="password" id="hd_${n}_key" autocomplete="new-password" placeholder="${d.key ? `saved ${esc(d.key)}` : "not set"}">`)}
    ${f("version", "Protocol", sel("version", ["3.1", "3.3", "3.4", "3.5"], d.version))}
    ${n === "switch" ? f("switch_dp", "Switch data point", txt("switch_dp", d.switch_dp, 'inputmode="numeric"'))
      + f("power_dp", "Power data point", txt("power_dp", d.power_dp, 'inputmode="numeric"')) + f("power_scale", "Power divided by", sel("power_scale", [1, 10, 100], d.power_scale))
      : f("temp_dp", "Temperature data point", txt("temp_dp", d.temp_dp, 'inputmode="numeric"')) + f("temp_scale", "Temperature divided by", sel("temp_scale", [1, 10, 100], d.temp_scale))
        + f("hum_dp", "Humidity data point", txt("hum_dp", d.hum_dp, 'inputmode="numeric"'))}
    <div class="row"><span class="hint"></span><button class="btn" type="submit">Save ${title.toLowerCase()}</button></div>
  </div></form>`;
}
/** The connection state next to each device's title (updated on every poll, the form itself is kept). @param {any} s */
function devStatus(s) {
  for (const n of ["switch", "sensor"]) {
    const el = $("hdst_" + n); if (!el) continue;
    const d = s.devices[n], r = n === "switch" ? s.switch : s.sensor;
    el.innerHTML = !d.configured ? '<span class="badge warn">Not set up</span>' : r.error ? (r.no_power ? '<span class="badge warn">No power</span>' : `<span class="badge bad" title="${esc(r.error)}">No answer</span>`)
      : r.read_at ? `<span class="badge ok">Connected · v${esc(d.version)}</span>` : '<span class="badge">Waiting</span>';
  }
}
function validate() {
  const s = m.state.data; if (!s || !$("hSet")) return false;
  let msg = "";
  for (const el of /** @type {NodeListOf<HTMLInputElement>} */ (document.querySelectorAll("#hSet input.field"))) {
    const bad = !el.checkValidity(); el.classList.toggle("invalid", bad);
    if (bad && !msg) msg = `${el.closest(".row").querySelector("b").textContent}: ${el.type === "text" ? "a time like 07:00" : `${el.min}–${el.max}`}`;
  }
  $("hSetMsg").textContent = msg || (setDirty ? "Unsaved changes" : ""); $("hSetMsg").className = msg ? "hint badc" : "hint";
  $("hSave").disabled = !setDirty || !!msg; return !msg;
}
async function saveSettings() {
  if (!validate()) return;
  const s = m.state.data, v = (/** @type {string} */ k) => /** @type {HTMLInputElement} */ ($("hs_" + k)).value;
  /** @type {Record<string, any>} */
  const body = {day_from: v("day_from"), night_from: v("night_from"), frost_on: /** @type {HTMLInputElement} */ ($("hs_frost_on")).checked,
    shore_only: /** @type {HTMLInputElement} */ ($("hs_shore_only")).checked};
  for (const k of ["day_c", "night_c", "hysteresis_c", "max_c", "frost_c"]) body[k] = +v(k);
  for (const k of MIN) body[k] = Math.round(+v(k) * 60);
  body.notify = D.readNotify("hn-", EV);
  if (s.settings.frost_on && !body.frost_on && !(await D.confirm({title: "Switch the frost guard off?",
    text: "In Off the heater then stays off however cold it gets.", ok: "Switch off", cancel: "Keep it on", danger: true}))) return;
  if (s.settings.shore_only && !body.shore_only && !(await D.confirm({title: "Switch Shore power only off?",
    text: "The heater can then also run on the batteries through the inverter.", ok: "Switch off", cancel: "Keep it on", danger: true}))) return;
  try { await D.run(m, $("hSave"), () => D.api("hvac", "/api/settings", body), "Settings saved"); $("hBody").innerHTML = ""; } catch (e) {}
}
/** @param {string} n */
async function saveDevice(n) {
  const v = (/** @type {string} */ k) => { const el = /** @type {HTMLInputElement | null} */ ($(`hd_${n}_${k}`)); return el ? el.value.trim() : undefined; };
  /** @type {Record<string, any>} */
  const body = {ip: v("ip"), id: v("id"), key: v("key"), version: v("version")};
  if (n === "switch") { body.switch_dp = v("switch_dp"); body.power_dp = v("power_dp"); body.power_scale = +v("power_scale"); } else { body.temp_dp = v("temp_dp"); body.temp_scale = +v("temp_scale"); body.hum_dp = v("hum_dp"); }
  const btn = /** @type {HTMLButtonElement} */ (document.querySelector(`form[data-dev="${n}"] button[type=submit]`));
  try { await D.run(m, btn, () => D.api("hvac", `/api/devices/${n}`, body), "Device saved"); $("hBody").innerHTML = ""; } catch (e) {}
}

// ------------------------------------------------------------------ clicks
/** @param {Event} e */
async function onClick(e) {
  const t = /** @type {HTMLElement} */ (e.target), b = /** @type {HTMLElement | null} */ (t.closest("button"));
  if (!b) return;
  if (b.dataset.hview) { const was = view; view = b.dataset.hview; if (view === "settings" && was !== view) $("hBody").innerHTML = ""; m.render(); if (was !== view) { window.scrollTo(0, 0); D.poll(m, true); } return; }
  if (b.dataset.hspan) { span = b.dataset.hspan; m.render(); D.poll(m, true); return; }
  if (b.dataset.hespan) { espan = b.dataset.hespan; m.render(); D.poll(m, true); return; }
  if (b.id === "hDNsave") { saveDN(); return; }
  if (b.id === "hDNcancel") { dn = null; b.blur(); m.render(); return; }
  if (b.dataset.ntest) {
    const ch = D.notifyChoice("hn-", b.dataset.ntest);
    D.run(null, b, () => D.api("hvac", "/api/notify-test", {event: b.dataset.ntest, ...ch}), "Test sent").catch(() => {});
  }
}
// The mode buttons, on the Overview tile and on the page (the tile may be shown before the page is built).
document.addEventListener("click", e => {
  const b = /** @type {HTMLButtonElement | null} */ (/** @type {Element} */ (e.target).closest("[data-hmode]")); if (!b) return;
  const want = b.dataset.hmode, s = m.state.data; if (!s || s.mode === want && want !== "on") return;
  D.run(m, b, () => D.api("hvac", "/api/mode", {mode: want}), want === "on" ? `On for ${dur(s.settings.on_hold_s)}` : `Mode ${want === "off" ? "Off" : "Auto"}`).catch(() => {});
});
// Day / Night, on the Overview tile and on the page: the clock's own period again clears the pick
document.addEventListener("click", e => {
  const b = /** @type {HTMLElement | null} */ (/** @type {Element} */ (e.target).closest("[data-hper]")), s = m.state.data; if (!b || !s) return;
  const p = b.dataset.hper || "day";
  if (p === ((s.decision || {}).period === "night" ? "night" : "day")) { if (pick) clearTimeout(pick.timer); pick = null; } else keepPick(p);
  redraw();
});
// − and +, on the Overview tile and on the page (the tile may be shown before the page is built)
document.addEventListener("click", e => {
  const b = /** @type {HTMLElement | null} */ (/** @type {Element} */ (e.target).closest("[data-hstep]")); if (b) stepTarget(+(b.dataset.hstep || 0));
});
// the handle on the dial's rim (the user's choice of 2026-12-12): drag it round, or tap the ring; a tap in the middle of the
// Overview tile's dial still opens the page
document.addEventListener("pointerdown", e => {
  const svg = /** @type {SVGSVGElement | null} */ (/** @type {Element} */ (e.target).closest("[data-hdial]")), s = m.state.data; if (!svg || !s) return;
  const r = svg.getBoundingClientRect();
  if (Math.hypot(e.clientX - (r.left + r.width / 2), e.clientY - (r.top + r.height / 2)) < r.width * 0.3) return;
  e.preventDefault(); svg.setPointerCapture(e.pointerId);
  if (pick) keepPick();
  drag = {svg, px: +(svg.dataset.hdial || TILE_PX)}; dragTo(dialAt(e, svg, s.settings));
  const move = (/** @type {PointerEvent} */ ev) => dragTo(dialAt(ev, svg, s.settings));
  const end = () => {
    svg.removeEventListener("pointermove", move); svg.removeEventListener("pointerup", end); svg.removeEventListener("pointercancel", end);
    drag = null; lastTile = "";
    if (tgt) { if (tgt.v === s.settings[tgt.key]) tgt = null; else tgt.timer = window.setTimeout(sendTarget, 1200); }
    redraw();
  };
  svg.addEventListener("pointermove", move); svg.addEventListener("pointerup", end); svg.addEventListener("pointercancel", end);
});
document.addEventListener("click", e => {
  const svg = /** @type {Element} */ (e.target).closest("[data-hdial]"); if (!svg || !svg.closest(".tile")) return;
  const r = svg.getBoundingClientRect();
  if (Math.hypot(e.clientX - (r.left + r.width / 2), e.clientY - (r.top + r.height / 2)) < r.width * 0.3) location.hash = "#hvac";
});
D.register(m);
