/* Probe (2026-12-02, GitHub issue #1114): the Test dialog of a PID whose reply
   was not whole: longer than a PID reads, or ended early by the OBD chip. The
   firmware answers `cut` with a sentence (`note`); the dialog shows that
   sentence in one line, the values in front of the reply's end and "-" for
   the ones behind it, and keeps the reply's bytes in a box that scrolls. A
   reply that came whole shows no such line. Runs over the mock API.
   usage: node probe_test_cut.mjs   (python make_preview.py first; npm i jsdom; node >= 20) */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) fails++; };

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
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
      w.Element.prototype.scrollIntoView = () => {};
    },
  });
  const w = dom.window;
  w.addEventListener("error", (e) => errs.push("window.onerror: " + e.message));
  w.addEventListener("unhandledrejection", (e) => errs.push("unhandledrejection: " + ((e.reason && e.reason.message) || e.reason)));
  const $ = (sel) => w.document.querySelector(sel), $$ = (sel) => [...w.document.querySelectorAll(sel)];
  const text = () => (($("#view") || {}).textContent || "").replace(/\s+/g, " ");
  return { w, errs, $, $$, text, M: () => w.__mockState };
}

const cfg = { groups: [{ name: "default", enabled_default: true, period_ms: 1000 }],
  pids: [{ name: "DoorLog", type: "custom", cmd: "220123", init: "ATSH745;ATFCSH745;ATFCSD300000;ATFCSM1;ATCRA765;", group: "default", period_ms: 0,
    parameters: [{ name: "Stamp001", expression: "[B9:B12]", unit: "s" }, { name: "Stamp300", expression: "[B2401:B2404]", unit: "s" }] }],
  filters: [] };

async function run(preset) {
  const p = boot("#/automate/parameters", { autopidCfg: cfg, ...preset });
  await sleep(1800);
  if (!/DoorLog/.test(p.text())) { p.w.location.hash = "#/automate"; p.w.dispatchEvent(new p.w.Event("hashchange")); await sleep(1500); }
  const tab = p.$$("#view .seg button").find((x) => /Custom PIDs/.test(x.textContent));
  if (tab) { tab.click(); await sleep(600); }
  const rowOf = () => p.$$("#view .pidrow").find((r) => [...r.querySelectorAll("input.mono")].some((i) => i.value === "220123") || r.textContent.includes("220123"));
  let row = rowOf();
  const caret = row && !row.classList.contains("open") && row.querySelector(".caret");
  if (caret) { caret.click(); await sleep(400); }
  row = rowOf();
  const test = row && [...row.querySelectorAll("button")].find((b) => /^Test$/.test(b.textContent.trim()));
  if (test) { test.click(); await sleep(900); }
  const dlg = p.$(".modal");
  return { p, row, test, dlg, body: dlg ? dlg.textContent.replace(/\s+/g, " ") : "" };
}

(async () => {
  /* ---- a reply that was cut ---- */
  let r = await run({ testCut: true });
  check("cut: the row and its Test button are there", !!r.row && !!r.test);
  check("cut: the dialog opens", !!r.dlg && /Test: DoorLog/.test(r.body), r.body.slice(0, 80));
  const line = r.dlg && r.dlg.querySelector("[data-test-cut]");
  check("cut: one line says it, in the firmware's own sentence",
    !!line && line.textContent === "The reply is longer than a row reads (1280 bytes, 160 frames of 8): what is behind B1279 is not read",
    line && line.textContent);
  check("cut: the line is a warning, not an error", !!line && /var\(--warning\)/.test(line.getAttribute("style") || ""));
  const vals = r.dlg ? [...r.dlg.querySelectorAll("b.mono")].map((b) => b.textContent) : [];
  check("cut: the value in front of the cut is shown, the one behind it is \"-\"", vals.length === 2 && vals[0] === "1700000000" && vals[1] === "-", vals);
  const bytes = r.dlg && [...r.dlg.querySelectorAll(".help")].find((d) => /Reply bytes as the expressions count them/.test(d.textContent));
  check("cut: the reply's bytes scroll in a box of their own", !!bytes && /max-height:\s*132px/.test(bytes.getAttribute("style") || "") && /overflow:\s*auto/.test(bytes.getAttribute("style") || ""));
  check("cut: all 1280 bytes are in the box", !!bytes && bytes.querySelector(".mono").textContent.split(" ").length === 1280);
  check("cut: the Test call asked with both expressions", ((r.p.M().lastTest || {}).expressions || []).length === 2);
  check("cut: no script error", r.p.errs.length === 0, r.p.errs.slice(0, 2));

  /* ---- a reply the chip ended early ---- */
  r = await run({ testCut: "early" });
  const early = r.dlg && r.dlg.querySelector("[data-test-cut]");
  check("early: one line says how much came and what sets the chip's wait",
    !!early && early.textContent === "The reply ended early: 13 of 483 bytes came (the next frame did not come within the OBD chip's wait: ATST in the row's init sets it, ATAT0 keeps it from shrinking)",
    early && early.textContent);
  check("early: a warning too", !!early && /var\(--warning\)/.test(early.getAttribute("style") || ""));
  const ev = r.dlg ? [...r.dlg.querySelectorAll("b.mono")].map((b) => b.textContent) : [];
  check("early: the value in front of the end is shown, the one behind it is \"-\"", ev.length === 2 && ev[0] === "1700000000" && ev[1] === "-", ev);
  check("early: no script error", r.p.errs.length === 0, r.p.errs.slice(0, 2));

  /* ---- a reply that came whole ---- */
  r = await run({});
  check("whole: the dialog opens", !!r.dlg && /Test: DoorLog/.test(r.body));
  check("whole: no line about a cut", !!r.dlg && !r.dlg.querySelector("[data-test-cut]") && !/longer than a row reads|ended early/.test(r.body));
  check("whole: no script error", r.p.errs.length === 0, r.p.errs.slice(0, 2));

  console.log(fails ? "PROBE TEST CUT FAIL (" + fails + ")" : "PROBE TEST CUT PASS");
  process.exit(fails ? 1 : 0);
})();
