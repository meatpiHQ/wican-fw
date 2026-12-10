/* Probe (2026-12-11, components pull request 22 and our part on top): Trouble Codes >
   Code databases with databases in flash and on the SD card. The list must say where
   each one is stored, give a `.db` file that is no database no count, and say what
   the device left out (databases beyond the eight, files too large to be one, a card
   that could not be read). Runs over the mock API (the preset `dtcDb` is what
   GET /api/autopid/dtc/db answers).
   usage: node probe_dtc_db.mjs   (npm i jsdom first; node >= 20; after make_preview.py) */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra).slice(0, 260) + "]" : "")); if (!ok) fails++; };

function boot(hash, preset) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + ((e.detail && e.detail.stack) || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/" + hash,
    pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = preset;
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
    },
  });
  const w = dom.window;
  return {
    w, errs,
    section: () => [...w.document.querySelectorAll("#view .section, #view section, #view .card")].find((c) => /DTC databases/.test(c.textContent)) || w.document.querySelector("#view"),
    rows: () => [...w.document.querySelectorAll("#view table tbody tr")].map((tr) => [...tr.querySelectorAll("td")].map((td) => td.textContent.trim())),
    text: () => (w.document.querySelector("#view") || {}).textContent || "",
  };
}

(async () => {
  { /* flash and card, a stray file, and what was left out */
    const p = boot("#/dtc/databases", { dtcDb: { max: 8, sd: true, hidden: 2, too_large: 1,
      dbs: [{ name: "0_mycar", entries: 12, bytes: 640, where: "flash" },
        { name: "generic", entries: 10306, bytes: 577211, where: "sd" },
        { name: "notes", unreadable: true, bytes: 20, where: "sd" }] } });
    await sleep(1500);
    const r = p.rows().filter((x) => x.length >= 4);
    check("three rows, each with where it is stored", r.length === 3 && r[0][0] === "0_mycar" && /Flash/.test(r[0][3]) && /SD card/.test(r[1][3]) && /SD card/.test(r[2][3]), r.map((x) => x.slice(0, 4)));
    check("the counts as the device gave them", /12/.test(r[0][1]) && /10[,.\s]?306/.test(r[1][1]), [r[0][1], r[1][1]]);
    check("a file that is no database has no count", r[2][1] === "not a database", r[2][1]);
    check("no -1 and no 'undefined' anywhere in the list", !/-1|undefined|NaN/.test(r.map((x) => x.join(" ")).join(" ")));
    const t = p.text();
    check("the line for databases beyond the eight", /2 more databases not shown \(limit 8\)/.test(t));
    check("the line for a file too large to be a database", /1 file is too large to be a database \(over 2 MB\) and left out/.test(t));
    check("no card error line when the card read", !/SD card could not be read/.test(t));
    check("no JS errors", p.errs.length === 0, p.errs.slice(0, 2));
  }
  { /* a card that could not be read, two files too large */
    const p = boot("#/dtc/databases", { dtcDb: { max: 8, sd: false, sd_error: true, too_large: 2,
      dbs: [{ name: "generic", entries: 3, bytes: 90, where: "flash" }] } });
    await sleep(1500);
    const t = p.text();
    check("the card's error line", /SD card could not be read/.test(t));
    check("the plural of the too large line", /2 files are too large to be a database/.test(t));
    check("no JS errors", p.errs.length === 0, p.errs.slice(0, 2));
  }
  { /* nothing stored, a card in the slot */
    const p = boot("#/dtc/databases", { dtcDb: { max: 8, sd: true, dbs: [] } });
    await sleep(1500);
    check("the empty list names both places", /No databases/.test(p.text()) && /in the flash or on the SD card/.test(p.text()));
    check("no JS errors", p.errs.length === 0, p.errs.slice(0, 2));
  }
  console.log(fails ? `DTC DB PROBE FAIL (${fails})` : "DTC DB PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
