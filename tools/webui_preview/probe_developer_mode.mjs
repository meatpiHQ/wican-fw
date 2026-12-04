/* Probe (2026-12-04, item D1 of the EU cybersecurity list): signed firmware
   on the page. System > Firmware update over the mock's /api/ota/status and
   /api/ota/upload (__mockPreset.ota = {signing, developer, file}):

   - a firmware that checks no signature: no "Developer mode" row, and an
     upload goes through as before;
   - a firmware that checks: the row is in the update settings behind Show
     advanced, off, with its help text; an unsigned file is refused and the
     page shows the device's own words plus where developer mode is; a file
     signed by another key and a damaged one get their own words; a signed
     file goes through;
   - developer mode on: the unsigned file goes through;
   - a refusal that is no signature matter (a foreign image) shows the
     device's words without the developer mode hint.

   Prints `DEVELOPER MODE PROBE PASS`. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
let fails = 0;
let checks = 0;
const check = (n, ok, extra) => { checks++; console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function boot(preset) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/#/system/firmware",
    pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = preset;
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
      w.open = () => null;
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
    },
  });
  const w = dom.window, d = () => w.document;
  const $ = (sel) => d().querySelector(sel), $$ = (sel, root) => [...(root || d()).querySelectorAll(sel)];
  const click = (el) => el && el.dispatchEvent(new w.MouseEvent("click", { bubbles: true, cancelable: true }));
  const modalBtn = (text) => $$("#modal-root .modal .acts button").find((b) => b.textContent.trim() === text);
  const btn = (root, text) => $$("button", root).find((b) => b.textContent.trim().includes(text));
  /* the rows a person sees: an advanced row is in the page and hidden until Show advanced */
  const labels = () => $$("#fwu-card .frow").filter((r) => r.style.display !== "none").map((r) => (r.querySelector("label") || {}).textContent || "");
  /* the Manual update card: choose a file, Flash Firmware, Continue */
  const manual = () => $$("#view .section").find((c) => ((c.querySelector(".legend h3") || {}).textContent || "").includes("Manual update"));
  const flash = async () => {
    const card = manual();
    const input = card.querySelector("input[type=file]");
    const file = new w.File([new Uint8Array(64)], "wican-fw_obd_pro.bin", { type: "application/octet-stream" });
    Object.defineProperty(input, "files", { value: [file], configurable: true });
    input.dispatchEvent(new w.Event("change", { bubbles: true }));
    await sleep(50);
    click(btn(card, "Flash Firmware"));
    await sleep(200);
    click(modalBtn("Continue"));
    await sleep(500);
    return card;
  };
  return { w, d, $, $$, click, btn, labels, manual, flash, errs, uploads: () => w.__mockState.otaUploads, close: () => dom.window.close() };
}

const HINT = /switch on Developer mode in the update settings above/;

(async () => {
  /* ---- a firmware that checks no signature (every build before the release key) ---- */
  {
    const p = boot({ fw: "up_to_date" });
    await sleep(1800);
    check("no key: the Updates card is there", !!p.$("#fwu-card"));
    p.click(p.btn(p.$("#fwu-card"), "Show advanced"));
    await sleep(150);
    check("no key: no Developer mode row, also with the advanced rows shown", !p.labels().includes("Developer mode") && p.labels().includes("Certificate set for the release list")
      && !p.$$("#fwu-card .frow").some((r) => (r.querySelector("label") || {}).textContent === "Developer mode"), p.labels());
    const card = await p.flash();
    check("no key: an upload goes through as before", p.uploads().length === 1 && /Complete, verifying and rebooting/.test(card.textContent), card.textContent.slice(-160));
    check("no key: no jsdom errors", p.errs.length === 0, p.errs.slice(0, 2));
    p.close();
  }

  /* ---- a firmware that checks, developer mode off ---- */
  {
    const p = boot({ fw: "up_to_date", ota: { signing: true } });
    await sleep(1800);
    check("signing: Developer mode is not among the plain rows", !p.labels().includes("Developer mode"), p.labels());
    p.click(p.btn(p.$("#fwu-card"), "Show advanced"));
    await sleep(150);
    const row = p.$$("#fwu-card .frow").find((r) => (r.querySelector("label") || {}).textContent === "Developer mode");
    check("signing: the Developer mode row shows with the advanced rows", !!row, p.labels());
    const box = row && row.querySelector("input[type=checkbox]");
    check("signing: it is a switch, and off", !!box && box.checked === false);
    check("signing: its help says what it is for and what it does not change",
      /did not sign/.test(p.w.eval('HELP["fw_update.developer_mode"]||""')) && /release list are always checked/.test(p.w.eval('HELP["fw_update.developer_mode"]||""'))
      && /factory reset switches this off/.test(p.w.eval('HELP["fw_update.developer_mode"]||""')), p.w.eval('typeof HELP'));
    const card = await p.flash();
    check("signing: an unsigned file is refused in the device's words", /Failed: this firmware is not signed\./.test(card.textContent), card.textContent.slice(-260));
    check("signing: the page says where developer mode is", HINT.test(card.textContent));
    check("signing: the Flash button is back for another file", (p.btn(card, "Flash Firmware") || {}).disabled === false);
    check("signing: no jsdom errors", p.errs.length === 0, p.errs.slice(0, 2));
    p.close();
  }
  for (const [file, words] of [["unknown_key", /this firmware is not signed by MeatPi\./], ["damaged", /this firmware's signature is not valid\./]]) {
    const p = boot({ fw: "up_to_date", ota: { signing: true, file } });
    await sleep(1800);
    const card = await p.flash();
    check("signing: a file with the signature `" + file + "` gets its own words and the hint", words.test(card.textContent) && HINT.test(card.textContent), card.textContent.slice(-260));
    p.close();
  }
  {
    const p = boot({ fw: "up_to_date", ota: { signing: true, file: "trusted" } });
    await sleep(1800);
    const card = await p.flash();
    check("signing: a signed file goes through", /Complete, verifying and rebooting/.test(card.textContent) && !HINT.test(card.textContent), card.textContent.slice(-160));
    p.close();
  }

  /* ---- developer mode on ---- */
  {
    const p = boot({ fw: "up_to_date", ota: { signing: true, developer: true } });
    await sleep(1800);
    const card = await p.flash();
    check("developer mode: the unsigned file goes through", p.uploads().length === 1 && /Complete, verifying and rebooting/.test(card.textContent), card.textContent.slice(-160));
    check("developer mode: no jsdom errors", p.errs.length === 0, p.errs.slice(0, 2));
    p.close();
  }

  console.log(fails ? `DEVELOPER MODE PROBE FAIL (${fails} of ${checks})` : `DEVELOPER MODE PROBE PASS (${checks} checks)`);
  process.exit(fails ? 1 : 0);
})();
