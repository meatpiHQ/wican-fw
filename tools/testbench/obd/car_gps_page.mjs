/* The page leg of the car GPS bench (2026-12-11): the unit's own embedded page, in
   Chrome, against the unit. Run by car_gps_bench.py while its car's frames are on the
   bus and the unit serves the car's fix (`gps_sources` = the list given with --order,
   the car first).

     p1  Status > System: the GPS row names the car as the source and counts no
         satellites (a car counts none)
     p2  USB > Status: a GPS receiver card, when a receiver is on the connector, does
         not show the car's place as the receiver's own fix
     p3  USB > Settings: the GPS card with the USB GPS receiver switch and the row
         "GPS sources, in order"
     p4  the three sources in the unit's order, each ticked and numbered
     p5  Lower priority on the first source: the rows change places, the new list is
         staged into Submit Changes
     p6  a source unticked: it leaves the staged list, its row loses its number
     p7  nothing was sent to the unit
     p8  no page error

   node tools/testbench/obd/car_gps_page.mjs --base http://localhost:18081
        [--out DIR] [--order car,usb,link]
   Prints PASS / FAIL lines and `PAGE LEG PASS` or `PAGE LEG FAIL`. Nothing is
   submitted: the unit's settings stay as they are. Needs the Playwright
   devDependency of tools/webui_preview (`npm install` there once) and Chrome. */
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(join(here, "..", "..", "webui_preview", "package.json"))("playwright");

const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : d; };
const base = arg("--base", "http://localhost:18081");
const out = arg("--out", "shots_car_gps");
const order = arg("--order", "car,usb,link").split(",");
mkdirSync(out, { recursive: true });

const NAME = { usb: /^USB connector/, link: /^ESPNetLink over the network/, car: /^The car's own GPS/ };
let failed = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra).slice(0, 320) + "]" : "")); if (!ok) failed++; return ok; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const b = await chromium.launch({ channel: "chrome" });
const page = await (await b.newContext({ viewport: { width: 1280, height: 1100 } })).newPage();
const pageErrors = [];
let puts = 0;      /* every settings document the page sent to the unit */
page.on("request", (rq) => { if (rq.method() !== "GET" && /\/api\/settings\//.test(rq.url())) puts++; });
page.on("pageerror", (e) => pageErrors.push(String(e.message || e)));
page.on("console", (m) => { if (m.type() === "error" && !/ERR_CONNECTION|ERR_EMPTY|ERR_TIMED|ERR_NETWORK|Failed to load resource/.test(m.text())) pageErrors.push(m.text()); });
const shot = async (name) => { try { await page.screenshot({ path: `${out}/${name}.png`, fullPage: true }); } catch (e) { } };
const card = (title) => page.evaluate((t) => {
  const c = [...document.querySelectorAll("#view .section")].find((s) => new RegExp(t).test(((s.querySelector("h3") || {}).textContent || "").trim()));
  if (!c) return null;
  const o = { __shown: c.style.display !== "none", __text: c.textContent };
  for (const dt of c.querySelectorAll(".kv dt")) o[dt.textContent.trim()] = (dt.nextElementSibling || {}).textContent || "";
  return o;
}, title);
/* the rows of "GPS sources, in order": the text, the tick, the look */
const sources = () => page.evaluate(() => [...document.querySelectorAll('#usb-gps-settings-card .frow[data-key="gps_sources"] .rowflex')].map((r) => ({
  text: (r.querySelector("span") || {}).textContent || "", on: !!(r.querySelector("input[type=checkbox]") || {}).checked,
  dim: /opacity/.test((r.querySelector("span") || {}).getAttribute("style") || "") })));
const staged = () => page.evaluate(() => { const d = store.pending.get("usb_acm_cli"); return d ? d.gps_sources : null; });
const submit = () => page.evaluate(() => (document.querySelector("#submitlabel") || {}).textContent || "");

try {
  /* ---- p1 ---- */
  await page.goto(base + "/#/status"); await sleep(6500);
  const sys = await card("^System$");
  check("p1: Status > System, the GPS row names the car and counts no satellites",
    !!sys && /car/i.test(sys.GPS || "") && !/satellites/.test(sys.GPS || "") && !/USB receiver|ESPNetLink/.test(sys.GPS || ""), sys && sys.GPS);
  await shot("1_status");

  /* ---- p2 ---- */
  await page.evaluate(() => { location.hash = "#/usb"; }); await sleep(6000);
  const rx = await card("^GPS receiver$");
  if (rx && rx.__shown) {
    check("p2: the GPS receiver card does not show the car's place as the receiver's fix",
      rx.Location === undefined && rx.Satellites === undefined && /car/i.test(rx.__text), rx.Fix);
  } else {
    console.log("NOTE p2: no receiver on the connector, no GPS receiver card to look at");
  }
  await shot("2_usb_status");

  /* ---- p3 ---- */
  await page.evaluate(() => { location.hash = "#/usb/settings"; }); await sleep(3000);
  const gc = await page.evaluate(() => {
    const c = document.querySelector("#usb-gps-settings-card");
    if (!c) return null;
    return { title: ((c.querySelector("h3") || {}).textContent || "").trim(),
      sw: !!c.querySelector('.frow[data-key="gps"] input[type=checkbox]'),
      row: ((c.querySelector('.frow[data-key="gps_sources"] label') || {}).textContent || "").trim() };
  });
  check("p3: USB > Settings, the GPS card with the receiver's switch and the sources row",
    !!gc && gc.title === "GPS" && gc.sw && gc.row === "GPS sources, in order", gc);

  /* ---- p4 ---- */
  let r = await sources();
  check("p4: the three sources in the unit's order, ticked and numbered",
    r.length === 3 && order.every((k, i) => NAME[k].test(r[i].text.replace(/^\d+\. /, "")) && r[i].on && r[i].text.startsWith((i + 1) + ". ")),
    r.map((x) => x.text.slice(0, 28) + (x.on ? "" : " (off)")));
  check("p4: nothing staged before a change", (await staged()) === null && /Saved/.test(await submit()), await submit());

  /* ---- p5 ---- */
  await page.locator('#usb-gps-settings-card .frow[data-key="gps_sources"] .rowflex').first().locator('button[title="Lower priority"]').click();
  await sleep(400);
  r = await sources();
  const moved = [order[1], order[0], order[2]];
  check("p5: Lower priority on the first source, the rows change places",
    r.length === 3 && moved.every((k, i) => NAME[k].test(r[i].text.replace(/^\d+\. /, ""))), r.map((x) => x.text.slice(0, 28)));
  check("p5: the new list is staged into Submit Changes",
    (await staged()) === moved.join(",") && /Submit Changes \(1\)/.test(await submit()), [await staged(), await submit()]);

  /* ---- p6 ---- */
  await page.locator('#usb-gps-settings-card .frow[data-key="gps_sources"] .rowflex').nth(2).locator("input[type=checkbox]").click();
  await sleep(400);
  r = await sources();
  check("p6: a source unticked leaves the staged list, its row loses its number",
    (await staged()) === moved.slice(0, 2).join(",") && r[2].on === false && r[2].dim && !/^\d+\. /.test(r[2].text),
    [await staged(), r[2]]);
  await shot("3_usb_settings_staged");

  /* ---- p7 ---- */
  check("p7: nothing was sent to the unit", puts === 0, puts);
} catch (e) {
  check("the page leg ran to its end", false, String(e && e.message || e).slice(0, 300));
  await shot("error");
}
check("p8: no page error", pageErrors.length === 0, pageErrors.slice(0, 3));
await b.close();
console.log(failed ? "PAGE LEG FAIL" : "PAGE LEG PASS");
process.exit(failed ? 1 : 0);
