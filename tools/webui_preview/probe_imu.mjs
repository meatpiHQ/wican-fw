/* Probe (2026-12-16, a user's request for the gyro): Advanced, Motion (IMU).
   The switch "Live motion data", and under it, only while it is on, the row
   "Live values" (acceleration and rotation in numbers) and the row "Level and
   direction" with its dialog in three steps (find level, find forward,
   check), which follows what the device says.

   Claims: live data is off as shipped and then neither the row nor the three
   choices show; switched on but not restarted the button is off and the line
   says why; the live values are the device's, about once a second, three axes
   in columns, "-" for a sensor that does not answer, and they stay what they
   were when one request fails; the widest values there are fit a phone; on a
   phone the name of every setting stands above its control; the row "Level
   and direction" reads like the page's other rows with a button: plain text
   at the left, a small button whose right edge is the row's, no status pill,
   on a desktop and on a phone, and nothing makes the page wider; the choices
   sit behind "Show advanced" with their units; looking and the dialog stage no
   setting; the dialog: Cancel before the start asks the device nothing, "Find
   level" starts, the bar moves, a car that moves is named, Cancel cancels, a
   failed one can be tried again, the steps follow the device by themselves,
   "Start over" changes nothing until "Find level"; a closed dialog stops
   asking; signs are words (braking, to the left).

   Layout is part of the claim, so this probe drives the page in Chrome
   (playwright) over the mock API.

   python make_preview.py && node probe_imu.mjs [--page <preview.html>] [--shots <dir>]
   ->  IMU PROBE PASS */
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(join(here, "package.json"))("playwright");
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : d; };
const PAGE = pathToFileURL(resolve(arg("--page", join(here, "preview.html")))).href;
const SHOTS = arg("--shots", "");
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };

const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

/* `imu` = what the device holds, `stored` = the component's stored settings */
async function open({ imu, stored, width = 1280, height = 900 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource/.test(m.text())) errors.push(m.text()); });
  await page.addInitScript(([i, v]) => {
    window.__mockPreset = { imu: i || {}, ...(v ? { imuManager: v } : {}) };
  }, [imu || null, stored || null]);
  await page.goto(PAGE + "#/advanced");
  await page.waitForFunction(() => [...document.querySelectorAll("#view .section h3")].some((x) => x.textContent === "Motion (IMU)"));
  await sleep(200);
  return page;
}
const card = (page) => page.locator("#view .section", { has: page.locator("h3", { hasText: /^Motion \(IMU\)$/ }) });
const shot = async (page, name, dialog) => { if (SHOTS) await (dialog ? page.locator("#modal-root .modal") : page.viewportSize().width < 500 ? page : card(page)).screenshot({ path: join(SHOTS, name) }); };
const view = (page) => page.evaluate(() => {
  const rows = [...document.querySelectorAll("#view .frow")].filter((r) => r.offsetParent && r.dataset.key && r.dataset.key !== "__advtoggle");
  const line = document.querySelector("[data-imulevel]"), btn = document.querySelector("[data-imuset]");
  const on = line && line.offsetParent, ctl = on ? line.closest(".ctl").getBoundingClientRect() : null, b = on ? btn.getBoundingClientRect() : null, l = on ? line.getBoundingClientRect() : null;
  return { keys: rows.map((r) => r.dataset.key), labels: rows.map((r) => r.querySelector("label").textContent.trim()),
    line: on ? line.textContent : null, btn: on ? btn.textContent : null, off: on ? btn.disabled : null,
    atRight: on ? Math.abs(b.right - ctl.right) <= 1.5 : null, beside: on ? b.left >= l.right - 0.5 && Math.abs((b.top + b.bottom) / 2 - (l.top + l.bottom) / 2) <= 2 : null,
    pill: on ? line.closest(".frow").querySelectorAll(".chip").length : null, btnClass: on ? btn.className : null,
    width: document.documentElement.scrollWidth, dirty: window.eval("store").dirty.size };
});
const dialog = (page) => page.evaluate(() => {
  const m = document.querySelector("#modal-root.on .modal");
  if (!m) return null;
  return { title: (m.querySelector("h3") || {}).textContent, view: (m.querySelector("[data-imudlg]") || { dataset: {} }).dataset.imudlg, text: m.textContent,
    bar: m.querySelector(".meter i") ? m.querySelector(".meter i").style.width : null, buttons: [...m.querySelectorAll(".acts button")].map((b) => b.textContent) };
});
const press = (page, label) => page.locator("#modal-root .acts button", { hasText: new RegExp("^" + label + "$") }).click();
const device = (page, v) => page.evaluate((x) => Object.assign(window.__mockState.imu, x), v);
const held = (page) => page.evaluate(() => ({ ...window.__mockState.imu }));
const until = async (page, fn, ms = 4000) => { const t = Date.now(); let d; do { d = await dialog(page); if (fn(d)) return d; await sleep(60); } while (Date.now() - t < ms); return d; };

/* ---- as shipped ---- */
{
  const page = await open();
  const v = await view(page);
  check("live data ships off, without the row and the choices", v.keys.includes("live") && !v.keys.some((k) => ["livevalues", "level", "live_rate", "gyro_range", "accel_range"].includes(k)), v.keys);
  await page.locator("#view .frow .ibtn").first().click();
  const bubble = await page.locator(".ibubble").textContent();
  check("the bubble names the route, the stream and the sleep", /\/api\/imu/.test(bubble) && /\/ws\/imu/.test(bubble) && /Bluetooth/.test(bubble) && /sleeps/.test(bubble));
  await page.keyboard.press("Escape");
  /* switched on, not submitted: the device still runs without it */
  await page.evaluate(() => [...document.querySelectorAll("#view .frow")].find((r) => r.dataset.key === "live").querySelector("input").click());
  await sleep(150);
  const w = await view(page);
  check("the switch is named for all it carries", w.labels[w.keys.indexOf("live")] === "Live motion data" && /Acceleration, rotation and temperature/.test(await page.locator('#view .frow[data-key="live"] .help').textContent()), w.labels);
  check("switched on: both rows are there, right under the switch", w.keys.indexOf("livevalues") === w.keys.indexOf("live") + 1 && w.keys.indexOf("level") === w.keys.indexOf("live") + 2, w.keys);
  check("... the values wait for the restart too", /^Available after Submit/.test(await page.locator("[data-imulive]").textContent()) && (await page.locator(".axes").count()) === 0);
  check("... and waits for the restart: the button is off, the line says why", w.off === true && /Submit/.test(w.line), [w.line, w.btn]);
  check("the switch alone is staged", w.dirty === 1, w.dirty);
  await shot(page, "1_switched_on.png");
  await page.context().close();
}

/* ---- the row, wide and narrow ---- */
const LIVE = { live: true };
for (const [name, width] of [["desktop", 1280], ["phone", 390]]) {
  const bare = await open({ width });             /* the page without the row: its width is the measure */
  const widest = (await view(bare)).width;
  await bare.context().close();
  const states = [["none", "Not set up yet.", "Set up"], ["measuring", "Looking for level: keep the car still.", "View"], ["level", "Level found. WiCAN learns forward while you drive.", "View"], ["ready", null, "View"]];
  for (const [state, line, btn] of states) {
    const page = await open({ imu: { live: true, state, moving: true, time: 1797300000 }, stored: LIVE, width });
    const v = await view(page);
    check(name + ", " + state + ": the line and the button", (line ? v.line === line : /^Set up on .*2026\.$|^Set up on .*26\.$/.test(v.line)) && v.btn === btn && v.off === false, [v.line, v.btn]);
    check(name + ", " + state + ": a small plain button at the row's right edge, no pill, the page no wider", v.atRight && v.beside && v.pill === 0 && v.btnClass === "btn sm" && v.width <= widest, [v.atRight, v.beside, v.pill, v.btnClass, v.width, widest]);
    if (SHOTS && width < 500) await page.locator("[data-imuset]").scrollIntoViewIfNeeded();
    await shot(page, "2_row_" + name + "_" + state + ".png");
    await page.context().close();
  }
}

/* ---- the live values ---- */
for (const [name, width] of [["desktop", 1280], ["phone", 390]]) {
  const page = await open({ imu: { live: true }, stored: LIVE, width });
  const values = () => page.evaluate(() => { const a = document.querySelector(".axes"); if (!a) return null;
    const c = a.closest(".ctl").getBoundingClientRect(), cells = [...a.children].map((e) => e.textContent);
    return { cells: cells.join("|"), fits: [...a.children].every((e) => e.getBoundingClientRect().right <= c.right + 0.5), cols: new Set([...a.children].map((e) => Math.round(e.getBoundingClientRect().top))).size }; });
  const want = async (cells) => { const t = Date.now(); let v; do { v = await values(); if (v && v.cells === cells) return v; await sleep(60); } while (Date.now() - t < 3000); return v; };
  let w = await want("|X|Y|Z||Acceleration|0.02|-0.99|-0.13|g|Rotation|-1.1|-0.6|-1.4|°/s");
  check(name + ": acceleration and rotation, three axes in columns, with their units", w && /^\|X\|Y\|Z\|\|Acceleration\|0\.02\|-0\.99\|-0\.13\|g\|Rotation\|-1\.1\|-0\.6\|-1\.4\|°\/s$/.test(w.cells) && w.cols === 3 && w.fits, w);
  await device(page, { accel: { x: -15.99, y: -15.99, z: -15.99 }, gyro: { x: -1999.94, y: -999.9, z: -0.04 } });
  w = await want("|X|Y|Z||Acceleration|-15.99|-15.99|-15.99|g|Rotation|-2000|-999.9|0.0|°/s");
  check(name + ": they follow the device, and the widest there are fit", w && /\|-2000\|-999\.9\|0\.0\|/.test(w.cells) && w.fits, w);
  await device(page, { accel: null, gyro: null });
  w = await want("|X|Y|Z||Acceleration|-|-|-|g|Rotation|-|-|-|°/s");
  check(name + ": a sensor that does not answer shows as -", w && /Acceleration\|-\|-\|-\|g\|Rotation\|-\|-\|-/.test(w.cells), w);
  /* one request that fails changes nothing; the rate, and no two at a time */
  await page.evaluate(() => { const f = window.fetch; window.__imu = { n: 0, open: 0, most: 0, fail: true }; window.fetch = async (u, o) => {
    if (!String(u).endsWith("/api/imu")) return f(u, o);
    const s = window.__imu; s.n++; s.open++; s.most = Math.max(s.most, s.open);
    await new Promise((r) => setTimeout(r, s.slow || 0)); s.open--;
    if (s.fail) throw new TypeError("no answer");
    return f(u, o); }; });
  const before = await page.locator("[data-imulive]").textContent(), line = await page.locator("[data-imulevel]").textContent();
  await sleep(2600);
  const s = await page.evaluate(() => ({ ...window.__imu }));
  check(name + ": unanswered requests change nothing", s.n >= 2 && before === await page.locator("[data-imulive]").textContent() && line === await page.locator("[data-imulevel]").textContent() && !(await page.locator("[data-imuset]").isDisabled()), s);
  await page.evaluate(() => Object.assign(window.__imu, { fail: false, n: 0, most: 0 }));
  await sleep(4000);
  const r = await page.evaluate(() => ({ ...window.__imu }));
  check(name + ": about once a second", r.n >= 3 && r.n <= 5, r.n);
  await page.evaluate(() => Object.assign(window.__imu, { slow: 2500, n: 0, most: 0 }));
  await sleep(5500);
  const q = await page.evaluate(() => ({ ...window.__imu }));
  check(name + ": a slow device is never asked twice at a time", q.most === 1 && q.n <= 3, q);
  await page.locator('#view .frow[data-key="livevalues"] .ibtn').click();
  check(name + ": the bubble says which way the axes point", /X points right, Y away from you into the OBD port, Z up/.test(await page.locator(".ibubble").textContent()));
  await page.keyboard.press("Escape");
  if (width < 500) {
    const rows = await page.evaluate(() => [...document.querySelectorAll("#view .frow")].filter((x) => x.offsetParent && x.querySelector(":scope > label") && x.querySelector(":scope > .ctl")).map((x) => {
      const l = x.querySelector(":scope > label").getBoundingClientRect(), c = x.querySelector(":scope > .ctl").getBoundingClientRect();
      return [x.dataset.key, l.bottom <= c.top + 0.5 && Math.abs(l.left - c.left) < 1]; }));
    check("phone: the name of every setting stands above its control", rows.length >= 5 && rows.every((x) => x[1]), rows);
  }
  await page.context().close();
}

/* ---- the choices ---- */
{
  const page = await open({ imu: { live: true }, stored: LIVE });
  await page.locator("#view button", { hasText: "Show advanced" }).click();
  const v = await view(page);
  check("the three choices sit behind Show advanced", ["live_rate", "gyro_range", "accel_range"].every((k) => v.keys.includes(k)), v.labels);
  const opts = await page.evaluate(() => Object.fromEntries(["live_rate", "gyro_range", "accel_range"].map((k) => [k, [...[...document.querySelectorAll("#view .frow")].find((r) => r.dataset.key === k).querySelectorAll("option")].map((o) => o.textContent)])));
  check("their options carry units", opts.live_rate.join() === "25,50,100,200" && opts.gyro_range.join() === "±250 °/s,±500 °/s,±1000 °/s,±2000 °/s" && opts.accel_range.join() === "±2 g,±4 g,±8 g,±16 g", opts);
  await shot(page, "3_advanced.png");
  check("looking stages nothing", (await view(page)).dirty === 0);
  await page.context().close();
}

/* ---- the dialog from the start to the end ---- */
{
  const page = await open({ imu: { live: true, moving: true }, stored: LIVE });
  const calls = [];
  await page.exposeFunction("__note", (c) => calls.push(c));
  await page.evaluate(() => { const f = window.fetch; window.fetch = (u, o) => { if (String(u).includes("/api/imu")) window.__note((o && o.body) || "GET"); return f(u, o); }; });
  const posts = () => calls.filter((c) => c !== "GET");
  await page.locator("[data-imuset]").click();
  let d = await dialog(page);
  check("the dialog asks first", d.view === "ask" && d.title === "Find level" && /level ground/.test(d.text) && d.buttons.join() === "Cancel,Find level", d.buttons);
  await shot(page, "4_ask.png", true);
  await press(page, "Cancel");
  check("Cancel closes it and asks the device nothing", (await dialog(page)) === null && posts().length === 0, posts());

  await page.locator("[data-imuset]").click();
  await press(page, "Find level");
  d = await until(page, (x) => x && x.view === "measuring" && /moves/.test(x.text));
  check("a car that moves is named, the bar stands still", d && /The car moves/.test(d.text) && d.bar === "0%", d && [d.view, d.bar]);
  check("one measure went out", posts().length === 1 && /measure/.test(posts()[0]), posts());
  await shot(page, "5_moves.png", true);
  await press(page, "Cancel");
  await sleep(150);
  check("Cancel while it measures cancels on the device", /cancel/.test(posts()[1] || "") && (await held(page)).state === "none", posts());

  await page.locator("[data-imuset]").click();
  await press(page, "Find level");
  await until(page, (x) => x && x.view === "measuring");
  await device(page, { state: "none", failed: true });
  d = await until(page, (x) => x && x.view === "ask");
  check("a minute without rest: said, with another try", d && /did not stand still/.test(d.text) && d.buttons.join() === "Cancel,Try again", d && d.buttons);
  await shot(page, "6_failed.png", true);
  await device(page, { moving: false });
  await press(page, "Try again");
  d = await until(page, (x) => x && x.view === "measuring" && x.bar !== "0%");
  check("the bar moves", d && d.view === "measuring" && parseInt(d.bar) > 0, d && d.bar);
  await shot(page, "7_measuring.png", true);
  d = await until(page, (x) => x && x.view === "level");
  check("level found: step 2 comes by itself", d && d.title === "Find forward" && /0 of 2/.test(d.text) && /not yet/.test(d.text) && d.buttons.join() === "Start over,Close", d && d.text);
  await device(page, { starts: 1, bend: true });
  d = await until(page, (x) => x && /1 of 2/.test(x.text));
  check("it counts along with the device", /1 of 2/.test(d.text) && /seen/.test(d.text));
  await shot(page, "8_driving.png", true);
  await device(page, { state: "ready", car: { yaw_rate: -7.46, accel: -0.312, corner: 0.18, pitch: 2.1, roll: 0 } });
  d = await until(page, (x) => x && x.view === "ready" && /braking/.test(x.text));
  check("forward found: the values, their signs as words", d && d.title === "Check" && /0\.31 g braking/.test(d.text) && /0\.18 g to the left/.test(d.text) && /7\.5 °\/s to the right/.test(d.text) && /2\.1° nose up/.test(d.text) && /Roll0\.0°(?! to)/.test(d.text), d && d.text);
  await shot(page, "9_check.png", true);
  const before = posts().length;
  await press(page, "Start over");
  await sleep(700);
  d = await dialog(page);
  check("Start over asks first and changes nothing yet", d && d.view === "ask" && posts().length === before && (await held(page)).state === "ready", d && d.view);
  await press(page, "Cancel");
  await sleep(700);
  const n = calls.length;
  await sleep(1300);
  check("a closed dialog stops asking", calls.length - n <= 1 && (await dialog(page)) === null, calls.length - n);
  const v = await view(page);
  check("the row shows the result, and no setting was staged by any of it", /^Set up/.test(v.line) && v.btn === "View" && v.dirty === 0, [v.line, v.dirty]);
  await page.locator("[data-imuset]").click();
  d = await until(page, (x) => x && x.view === "ready");
  check("opened again it goes straight to the values", d && d.view === "ready");
  await press(page, "Done");
  await page.context().close();
}

check("no script error on the page", errors.length === 0, errors.slice(0, 3));
await browser.close();
console.log(fails ? "IMU PROBE FAIL (" + fails + ")" : "IMU PROBE PASS");
