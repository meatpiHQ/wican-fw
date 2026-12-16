/* Probe (2026-12-16, GitHub issue 1042): the Home Assistant card's switch
   "Keep connection open".

   Over https a push every second arrived every three: the handshake came with
   each. The connection now stays open between two pushes, on by default, and
   the card has a switch for it under Show advanced (Ali on the mock-up). The
   destinations' switch of the same name: probe_destinations.mjs.

   Covered: the row is under Show advanced, after Certificate set; it reads on
   with the device's default and off when it was switched off; the help says
   what both mean; switching it stages the setting and leaves the revision
   Home Assistant gave the webhook alone.
   Prints `KEEP OPEN PROBE PASS`. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra).slice(0, 300) + "]" : "")); if (!ok) fails++; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const errs = [];
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));

async function page(preset) {
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/#/automate/homeassistant",
    pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = preset;
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
    },
  });
  await sleep(1200);
  const d = dom.window.document;
  const card = [...d.querySelectorAll(".section")].find((c) => /Home Assistant/.test((c.querySelector("h3") || {}).textContent || ""));
  const rows = card ? [...card.querySelectorAll(".frow")] : [];
  const row = rows.find((r) => r.dataset.key === "keep_open");
  return { w: dom.window, card, rows, row, box: row && row.querySelector("input[type=checkbox]"), at: (k) => rows.findIndex((r) => r.dataset.key === k) };
}
/* out of sight until Show advanced: the row or a box around it is not shown */
const hidden = (p, el) => { for (let e = el; e && e !== p.card.parentNode; e = e.parentNode) if (p.w.getComputedStyle(e).display === "none" || e.hidden || (e.tagName === "DETAILS" && !e.open)) return true; return false; };

(async () => {
  const on = await page({});
  check("the card has the row, on by default", !!on.row && on.box.checked);
  if (!on.row) { console.log(errs); process.exit(1); }
  check("its name", /^Keep connection open$/.test(on.row.querySelector("label").textContent.trim()), on.row.querySelector("label").textContent);
  check("it is behind Show advanced, after Certificate set", hidden(on, on.row) && on.at("cert_set") >= 0 && on.at("keep_open") > on.at("cert_set") && !hidden(on, on.rows[on.at("interval_s")]));
  check("the help says what on and off mean", /a push every second arrives every second/.test(on.row.textContent) && /connects again for every push/.test(on.row.textContent), on.row.textContent);
  check("the revision stays out of the card", on.at("rev") < 0 && on.at("rev_sum") < 0);
  on.box.checked = false; on.box.dispatchEvent(new on.w.Event("change", { bubbles: true })); await sleep(100);
  check("switching it off reads Off and asks to apply", /Off/.test(on.row.textContent) && /Apply Configuration/i.test(on.w.document.body.textContent));
  check("no long dash in the card", !on.card.textContent.includes("\u2014"));
  on.w.close();

  const off = await page({ webhookKeepOpen: false });
  check("a device where it was switched off reads off", !!off.box && !off.box.checked);
  off.w.close();

  if (errs.length) { console.log("JS errors:"); errs.forEach((e) => console.log("  " + e)); fails++; }
  console.log(fails ? "KEEP OPEN PROBE FAIL" : "KEEP OPEN PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
