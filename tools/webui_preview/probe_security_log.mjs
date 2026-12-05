/* Probe (2026-12-04, RED / EN 18031 item F1): the security log on the page.
   All Settings > Security log gets a row "Records": how many records the
   device holds, and a View button that lists them, newest first, in plain
   words (who signed in, what was refused, what was changed, what was done
   with the trip data (2026-12-05), when and from where). The view is read
   only: it has a filter and a Close button, nothing
   that erases. A record's texts are the device's and partly a stranger's (the
   Origin of a refused site): they must reach the page as text. A record of a
   start before the clock was set says so instead of showing 1970. On a
   firmware without the route the row is not there at all.

   Layout is part of the claim (the button at the right edge, a list that
   scrolls inside the window on a phone), which jsdom does not do: this probe
   drives the page in Chrome (playwright) over the mock API.

   python make_preview.py && node probe_security_log.mjs [--page <preview.html>] [--shots <dir>]
   ->  SECURITY LOG PROBE PASS */
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(join(here, "package.json"))("playwright");
const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : d; };
const PAGE = pathToFileURL(arg("--page", join(here, "preview.html"))).href;
const SHOTS = arg("--shots", "");
if (SHOTS) mkdirSync(SHOTS, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };

const T = 1796374990;                           /* a time with the clock set */
const MARKUP = '<img src=x onerror="window.__pwned=1">';   /* what a hostile site may send as its Origin */
const rec = (seq, cls, event, via, who, detail, time, extra = {}) =>
  ({ seq, class: cls, event, via, who, detail, time, iso: "", boot: 2, uptime_s: 40 + seq, count: 1, span_s: 0, ...extra });
/* newest first, as the device answers */
const LOG = [
  rec(18, "change", "card_format", "console", "", "exfat", T + 60),
  rec(17, "data", "data_expired", "device", "", "oldest file, to make room", T + 50),
  rec(16, "change", "data_deleted", "http", "10.0.0.9", "dl_1764892800.db", T + 40),
  rec(15, "data", "data_read", "http", "10.0.0.9", "dl_1764892800.db", T + 30),
  rec(14, "data", "data_read", "http", "10.0.0.20", "track", T + 20),
  rec(13, "data", "data_read", "http", "10.0.0.20", "export", T + 10, { count: 240, span_s: 510 }),
  rec(12, "change", "from_the_future", "http", "10.0.0.9", "x", T),
  rec(11, "access", "cross_site_refused", "http", "10.0.0.9", MARKUP, T - 10),
  rec(10, "change", "firmware_installed", "http", "10.0.0.9", "6.0.0-beta.18 unsigned", T - 20),
  rec(9, "change", "developer_mode", "device", "", "on at this start", T - 30, { count: 3, span_s: 0 }),
  rec(8, "change", "backup_export", "http", "10.0.0.9", "encrypted", T - 40),
  rec(7, "change", "settings", "http", "10.0.0.9", "wifi_manager", T - 50),
  rec(6, "change", "token_created", "http", "127.0.0.1", "Home Assistant 1a2b3c4d", T - 60),
  rec(5, "access", "login", "http", "10.0.0.9", "", T - 70),
  rec(4, "access", "login_failed", "http", "10.0.0.9", "", T - 90, { count: 4, span_s: 12 }),
  rec(3, "access", "ble_paired", "ble", "", "", T - 100),
  rec(2, "change", "password", "http", "10.0.0.9", "set", 0, { boot: 1, uptime_s: 61 }),
  rec(1, "change", "factory_reset", "button", "", "", 0, { boot: 1, uptime_s: 3 }),
];
const of = (cls) => LOG.filter((e) => e.class === cls);
const ACCESS = of("access").length, CHANGE = of("change").length, DATA = of("data").length;
const MANY = Array.from({ length: 150 }, (_, i) => rec(150 - i, i % 2 ? "access" : "change", i % 2 ? "login_failed" : "settings", "http",
  "2001:db8:85a3:8d3:1319:8a2e:370:" + (1000 + i), i % 2 ? "" : "wifi_manager", T - i));

const browser = await chromium.launch({ channel: "chrome" });
const errors = [];

/* a page with its own mock scene, All Settings open and the Security log group unfolded */
async function scene(log, { width = 1280, height = 900 } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height } });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.addInitScript((l) => { window.__mockPreset = { securityLog: l }; }, log);
  await page.goto(PAGE + "#/allsettings");
  await page.waitForSelector("#view button.legend");
  page.widthBefore = await page.evaluate(() => document.documentElement.scrollWidth);
  const head = page.locator("#view button.legend", { has: page.locator("h3", { hasText: /^Security log$/ }) });
  page.groups = await head.count();
  if (!page.groups) return page;
  await head.click();
  await page.waitForFunction(() => document.querySelectorAll("#view .frow").length > 0);
  await sleep(300);                             /* the foot is appended with the rows */
  return page;
}
/* what the Security log group read. The page's own check at its start (the chip "changes since your last
   visit", 2026-12-05: the newest change, one record) is counted apart: `start` */
const START = "class=change&limit=1";
const state = (page) => page.evaluate((start) => { const all = window.__mockState.securityLogReads.slice();
  return { reads: all.filter((q) => q !== start), start: all.filter((q) => q === start).length,
    dirty: window.eval("store").dirty.size, pending: window.eval("store").pending.size }; }, START);
/* the row as the page shows it */
const row = (page) => page.evaluate(() => {
  const line = document.querySelector("#view [data-secstate]");
  if (!line) return null;
  const frow = line.closest(".frow"), btn = frow.querySelector("[data-secview]");
  const ctl = line.closest(".ctl").getBoundingClientRect(), rb = btn.getBoundingClientRect(), rl = line.getBoundingClientRect();
  return { label: frow.querySelector(":scope > label").textContent.trim(),
    labels: [...frow.parentElement.querySelectorAll(":scope > .frow > label")].map((l) => l.textContent.trim()),
    text: line.textContent.trim(), button: btn.textContent.trim(),
    atRight: Math.abs(rb.right - ctl.right) <= 1.5, beside: rb.left >= rl.right - 0.5 && rb.top < rl.bottom && rb.bottom > rl.top,
    inside: rb.right <= window.innerWidth };
});
/* the open view */
const view = (page) => page.evaluate(() => {
  const m = document.querySelector("#modal-root.on .modal");
  if (!m) return null;
  const list = m.querySelector("[data-seclist]"), r = m.getBoundingClientRect();
  return { title: (m.querySelector("h3") || {}).textContent, wide: m.classList.contains("wide"),
    acts: [...m.querySelectorAll(".acts .btn")].map((b) => b.textContent.trim()),
    buttons: [...m.querySelectorAll("button")].map((b) => b.textContent.trim()),
    inputs: m.querySelectorAll("input,select,textarea,a").length,
    tabs: [...m.querySelectorAll(".seg button")].map((b) => ({ text: b.textContent.trim(), on: b.classList.contains("on") })),
    rows: [...list.querySelectorAll("[data-secrec]")].map((d) => { const s = d.querySelectorAll(".help");
      return { seq: +d.getAttribute("data-secrec"), what: d.querySelector("b").textContent, when: s[0].textContent, from: s[1].textContent }; }),
    quiet: list.querySelector(":scope > .help") ? list.querySelector(":scope > .help").textContent.trim() : null,
    fits: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight,
    rowsInside: [...list.querySelectorAll("[data-secrec]")].every((d) => { const q = d.getBoundingClientRect(); return q.left >= r.left - 0.5 && q.right <= r.right + 0.5; }),
    scrolls: list.scrollHeight > list.clientHeight + 1, listWide: list.scrollWidth > list.clientWidth + 1,
    elements: list.querySelectorAll("img,script,iframe,a").length };
});
const tab = (page, text) => page.locator("#modal-root.on .modal .seg button", { hasText: text }).click();
const toastText = async (page, re) => { try { return await page.locator("#toasts .toast", { hasText: re }).first().textContent({ timeout: 3000 }); } catch { return null; } };
const openView = async (page) => { await page.locator("#view [data-secview]").click(); await page.waitForSelector("#modal-root.on .modal [data-seclist]"); await sleep(150); };

try {
  /* 1. the row: where it sits, what it says, the button at the right edge */
  let page = await scene(LOG);
  let r = await row(page);
  let s = await state(page);
  check("All Settings has a group Security log", page.groups === 1, page.groups);
  check("its last row is Records, under the generated rows", !!r && r.label === "Records" && r.labels.length >= 2 && r.labels[r.labels.length - 1] === "Records", r && r.labels);
  check("the row says how many records of each kind the device holds", !!r && r.text === ACCESS + " sign-ins and refusals, " + CHANGE + " changes, " + DATA + " trip data records", r && r.text);
  check("one View button, at the right edge and beside the text", !!r && r.button === "View" && r.atRight && r.beside && r.inside, r);
  check("the row asked the device for the counts with one record, not for the whole log", s.reads.length === 1 && s.reads[0] === "limit=1", s.reads);
  check("the page's check for changes since the last visit asked once, for one record", s.start === 1, s.start);
  check("the row does not widen the page", (await page.evaluate(() => document.documentElement.scrollWidth)) <= page.widthBefore);
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "security_log_1_row.png") });

  /* 2. the info bubble */
  await page.locator("#view [data-secstate]").locator("xpath=ancestor::div[contains(@class,'frow')][1]").locator("button.ibtn").click();
  const bub = await page.evaluate(() => { const b = document.querySelector(".ibubble"); if (!b) return null; const q = b.getBoundingClientRect();
    return { title: b.querySelector("b").textContent, text: b.querySelector("p").textContent, fits: q.left >= 0 && q.right <= window.innerWidth && q.top >= 0 && q.bottom <= window.innerHeight }; });
  check("the info bubble opens with the title Security log and fits the window", !!bub && bub.title === "Security log" && bub.fits, bub && { title: bub.title, fits: bub.fits });
  check("it says what is kept, how much, that no secret is in it and that a factory reset starts it over",
    !!bub && /who signed in, what was refused, what was changed/.test(bub.text) && /newest 128 of each kind/.test(bub.text)
    && /when trip data .+ was downloaded or deleted or the SD card was formatted/.test(bub.text)
    && /never holds a password or a token/.test(bub.text) && /factory reset starts it over/.test(bub.text) && /127\.0\.0\.1/.test(bub.text), bub && bub.text);
  await page.keyboard.press("Escape");
  check("Escape closes the bubble", (await page.locator(".ibubble").count()) === 0);

  /* 3. the view: every record, newest first, in words */
  await openView(page);
  let v = await view(page);
  s = await state(page);
  const when = await page.evaluate((t) => new Date(t * 1000).toLocaleString(), T - 70);
  const by = (seq) => v.rows.find((x) => x.seq === seq) || {};
  check("View opens a wide window titled Security log with one button, Close", !!v && v.title === "Security log" && v.wide && v.acts.join("|") === "Close", v && { title: v.title, wide: v.wide, acts: v.acts });
  check("it read the whole log for that, once", s.reads.length === 2 && s.reads[1] === "", s.reads);
  check("every record is listed, newest first", !!v && v.rows.map((x) => x.seq).join(",") === LOG.map((e) => e.seq).join(","), v && v.rows.map((x) => x.seq));
  check("the filter starts on All", !!v && v.tabs.map((t) => t.text + (t.on ? "*" : "")).join("|") === "All*|Sign-ins and refusals|Changes|Trip data", v && v.tabs);
  check("a sign-in, with its time in the page's date form and its sender", by(5).what === "Signed in" && by(5).when === when && by(5).from === "from 10.0.0.9", by(5));
  check("wrong passwords that repeated are one row with their number", by(4).what === "Wrong password, 4 times", by(4).what);
  check("a pairing over Bluetooth has no address: the way in words", by(3).what === "Bluetooth device paired" && by(3).from === "over Bluetooth", by(3));
  check("a settings change names the group as the page names it", by(7).what === "Settings changed: Wi-Fi", by(7).what);
  check("the password, a token, a backup and a firmware say what happened to them",
    by(2).what === "Admin password set" && by(6).what === "App token made: Home Assistant 1a2b3c4d" && by(8).what === "Backup downloaded: encrypted"
    && by(10).what === "Firmware installed: 6.0.0-beta.18 unsigned", [by(2).what, by(6).what, by(8).what, by(10).what]);
  check("developer mode counts its starts, and the device is named as the one that did it", by(9).what === "Developer mode: on at this start, 3 times" && by(9).from === "by the device itself", by(9));
  check("a factory reset with the button says so", by(1).what === "Factory reset" && by(1).from === "with the button", by(1));
  check("the logged values read by an app are one row with the number of reads and the app's address",
    by(13).what === "Trip data downloaded: the logged values, 240 times" && by(13).from === "from 10.0.0.20", by(13));
  check("a track and a log file that were downloaded say which", by(14).what === "Trip data downloaded: a GPS track"
    && by(15).what === "Trip data downloaded: dl_1764892800.db" && by(15).from === "from 10.0.0.9", [by(14).what, by(15).what]);
  check("a log file that somebody deleted is named, with the address that asked", by(16).what === "Trip data deleted: dl_1764892800.db" && by(16).from === "from 10.0.0.9", by(16));
  check("the logger making room is the device's own doing, in words",
    by(17).what === "Trip data removed by the logger: the oldest log file, to make room for a new one" && by(17).from === "by the device itself", by(17));
  check("a format of the card says what the card was found to be and that it was typed at the console",
    by(18).what === "SD card formatted (found: exfat)" && by(18).from === "at the console", by(18));
  check("a record from before the clock was set says so with its start, not a date of 1970",
    by(2).when === "before the clock was set (start 1, 61 s in)" && by(1).when === "before the clock was set (start 1, 3 s in)" && !v.rows.some((x) => /19[67]\d/.test(x.when)), [by(2).when, by(1).when]);
  check("an event that this page does not know is shown as one of a newer firmware", by(12).what === "Event of a newer firmware", by(12).what);
  check("a stranger's Origin is on the page as text: no element was made of it and nothing ran",
    by(11).what === "Request from another site refused: " + MARKUP && v.elements === 0 && (await page.evaluate(() => window.__pwned)) === undefined, by(11).what);
  check("nothing in the view erases, edits or links: the four filter buttons and Close",
    v.buttons.join("|") === "All|Sign-ins and refusals|Changes|Trip data|Close" && v.inputs === 0, { buttons: v.buttons, inputs: v.inputs });
  check("the window fits the screen and its rows stay inside it", v.fits && v.rowsInside && !v.listWide, { fits: v.fits, rowsInside: v.rowsInside, listWide: v.listWide });
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "security_log_2_view.png") });

  /* 4. the filter */
  await tab(page, "Changes");
  v = await view(page);
  check("Changes lists the changes only", v.rows.length === CHANGE && v.rows.map((x) => x.seq).join(",") === LOG.filter((e) => e.class === "change").map((e) => e.seq).join(",")
    && v.tabs.map((t) => (t.on ? "*" : "-")).join("") === "--*-", v.rows.map((x) => x.seq));
  await tab(page, "Sign-ins and refusals");
  v = await view(page);
  check("Sign-ins and refusals lists those only", v.rows.length === ACCESS && v.rows.map((x) => x.seq).join(",") === LOG.filter((e) => e.class === "access").map((e) => e.seq).join(",")
    && v.tabs.map((t) => (t.on ? "*" : "-")).join("") === "-*--", v.rows.map((x) => x.seq));
  await tab(page, "Trip data");
  v = await view(page);
  check("Trip data lists what was done with the recorded data only", v.rows.length === DATA && v.rows.map((x) => x.seq).join(",") === of("data").map((e) => e.seq).join(",")
    && v.tabs.map((t) => (t.on ? "*" : "-")).join("") === "---*", v.rows.map((x) => x.seq));
  await tab(page, "All");
  v = await view(page);
  s = await state(page);
  check("All lists everything again, and the filter asked the device nothing", v.rows.length === LOG.length && s.reads.length === 2, s.reads);
  await page.locator("#modal-root.on .modal .acts .btn", { hasText: "Close" }).click();
  await sleep(150);
  s = await state(page);
  check("Close closes the view and nothing is staged for Submit", (await page.locator("#modal-root.on").count()) === 0 && s.dirty === 0 && s.pending === 0, s);

  /* 5. the device stops answering between the row and the click */
  await page.evaluate(() => { window.__mockState.securityLog = null; });
  await page.locator("#view [data-secview]").click();
  const failToast = await toastText(page, /Could not read the security log/);
  check("a read that fails says so and opens nothing", !!failToast && (await page.locator("#modal-root.on").count()) === 0, failToast);
  await page.context().close();

  /* 6. a full log on a phone: the list scrolls inside the window, long addresses wrap */
  page = await scene(MANY, { width: 390, height: 800 });
  r = await row(page);
  check("on a phone the row keeps its button inside the screen", !!r && r.inside && r.text === "75 sign-ins and refusals, 75 changes, 0 trip data records", r);
  check("the row does not widen the phone's page", (await page.evaluate(() => document.documentElement.scrollWidth)) <= page.widthBefore);
  await openView(page);
  v = await view(page);
  check("150 records are all there and the list scrolls inside the window", v.rows.length === 150 && v.scrolls && v.fits, { rows: v.rows.length, scrolls: v.scrolls, fits: v.fits });
  check("a long IPv6 sender wraps: no row is wider than the window", v.rowsInside && !v.listWide, { rowsInside: v.rowsInside, listWide: v.listWide });
  check("the filter fits the phone's window", await page.evaluate(() => { const m = document.querySelector("#modal-root.on .modal").getBoundingClientRect();
    return [...document.querySelectorAll("#modal-root.on .seg button")].every((b) => { const q = b.getBoundingClientRect(); return q.left >= m.left && q.right <= m.right; }); }));
  if (SHOTS) await page.screenshot({ path: join(SHOTS, "security_log_3_phone.png") });
  await page.context().close();

  /* 7. an empty log, and one record of each kind */
  page = await scene([]);
  r = await row(page);
  check("an empty log says 0 of each", !!r && r.text === "0 sign-ins and refusals, 0 changes, 0 trip data records", r && r.text);
  await openView(page);
  v = await view(page);
  check("its view says that there is no record yet", v.rows.length === 0 && v.quiet === "No record yet.", v.quiet);
  await tab(page, "Changes");
  v = await view(page);
  check("and a filter on it says that there is none of this kind", v.quiet === "No record of this kind.", v.quiet);
  await page.context().close();
  page = await scene([14, 5, 1].map((n) => LOG.find((e) => e.seq === n)));
  r = await row(page);
  check("one record of each kind is counted in the singular", !!r && r.text === "1 sign-in or refusal, 1 change, 1 trip data record", r && r.text);
  await page.context().close();

  /* 8. a firmware without the route: the group opens, the row is not there */
  page = await scene(null);
  r = await row(page);
  check("on a firmware without the route there is no Records row and no View button",
    r === null && (await page.locator("#view [data-secview]").count()) === 0 && (await page.locator("#view .frow").count()) >= 1);
  await page.context().close();

  /* the mock answers a route that is not there with 404, which Chrome notes on its console */
  const real = errors.filter((e) => !/404/.test(e));
  check("no page error and no console error", real.length === 0, real.slice(0, 3));
} catch (e) {
  check("the probe ran to its end", false, String(e && e.stack || e).slice(0, 600));
} finally {
  await browser.close();
}
console.log(fails ? `SECURITY LOG PROBE FAIL (${fails})` : "SECURITY LOG PROBE PASS");
process.exit(fails ? 1 : 0);
