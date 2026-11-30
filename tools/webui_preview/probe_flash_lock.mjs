/* ECU flash lock bar probe (2026-11-30): a script that flashes an ECU locks
   the device from its point of no return. A run that fails, or a restart in
   the middle, keeps the vehicle bus locked until a recovery run ends well or
   somebody releases the lock. Until this bar the web page said nothing of it:
   no polling, no OBD app, and a status page that looked like any other day.
   The bar under the header reads GET /api/scripts/status?brief=1 (at the
   start, every 30 s, and at once when the device comes back), shows on every
   view, and offers Release behind a dialog for a flash that did not finish.
   A flash that is being written right now gets the bar without the button.
   Prints FLASH LOCK PROBE PASS. Runs over the mock API (~70 s: one leg waits
   for the page's own 30 s read; the others ask through the page's function). */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const errs = [];
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => errs.push(e.message));
const dom = new JSDOM(html, { runScripts: "dangerously", url: "http://wican.local/#/status", pretendToBeVisual: true, virtualConsole: vc,
  beforeParse(w) { w.__mockPreset = { apDefaultPassword: false }; w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} }); w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null; w.Element.prototype.scrollIntoView = () => {}; } });
const w = dom.window, d = () => w.document;
w.addEventListener("error", (e) => errs.push("window.onerror: " + e.message));
const $ = (s) => d().querySelector(s), $$ = (s) => [...d().querySelectorAll(s)];
const M = () => w.__mockState;
const bar = () => $("#flashbar");
const shown = () => !!bar() && !bar().hidden;
const text = () => (bar() ? bar().textContent : "");
const btn = () => (bar() ? bar().querySelector("button") : null);
const modalOn = () => $("#modal-root").classList.contains("on");
const modalText = () => $("#modal-root").textContent;
const acts = () => $$("#modal-root .acts button");
const press = (label) => { const b = acts().find((x) => x.textContent === label); if (b) b.click(); return !!b; };
const toasts = () => $$(".toast").map((t) => t.textContent);
const clearToasts = () => { for (const t of $$(".toast")) t.remove(); };
const until = async (fn, ms) => { const t = Date.now(); while (Date.now() - t < ms) { if (fn()) return true; await sleep(150); } return !!fn(); };
/* the lock changes on the device; the page learns it at its next read */
const lockIs = async (lock, commit, running) => { M().flashLock = lock === null ? null : { lock, commit: commit || "", running: !!running }; await w.refreshFlashLock(); await sleep(50); };

/* leg A: an idle device */
check("A: the page asks for the lock in its brief form at the start", await until(() => M().flashStatusReads >= 1, 6000), M().flashStatusReads);
check("A: the bar sits in the content area, above the page", !!bar() && bar().parentElement === $("main.content") && !!(bar().compareDocumentPosition($("#view")) & 4));
check("A: nothing is locked: no bar", !shown());

/* leg B: a flash fails behind its point of no return; the page finds out by itself */
const LABEL = "MSD80 application";
const reads0 = M().flashStatusReads, t0 = Date.now();
M().flashLock = { lock: "failed", commit: LABEL, running: false };
check("B: the page's own read shows the bar within 36 s", await until(shown, 36000), Math.round((Date.now() - t0) / 1000) + " s");
check("B: that read came from the page (one read, not a flood)", M().flashStatusReads - reads0 === 1, M().flashStatusReads - reads0);
check("B: it says the flash did not finish, with the script's own label", text().includes("An ECU flash did not finish (\"" + LABEL + "\")."), text());
check("B: it says what is locked and how it ends", /The vehicle bus is locked: no polling and no OBD apps until the flashing tool recovers it, or you release the lock\./.test(text()), text());
check("B: it is the fault kind", bar().classList.contains("dead"));
check("B: one button, Release, on the right", !!btn() && btn().textContent === "Release…" && btn().classList.contains("sb-hold") && bar().querySelectorAll("button").length === 1);
for (const hash of ["#/setup", "#/automate", "#/settings", "#/status"]) {
  w.location.hash = hash; await sleep(700);
  check("B: the bar stays on " + hash, shown() && text().includes("did not finish"));
}

/* leg C: Release asks first */
btn().click();
check("C: Release opens a dialog", await until(modalOn, 2000) && /Release the lock\?/.test(modalText()), modalText().slice(0, 60));
check("C: the dialog names the flash and what may be broken", modalText().includes("A script started writing an ECU and did not finish (\"" + LABEL + "\"). That ECU may not start."), modalText());
check("C: it points at the recovery first", /run its recovery first/.test(modalText()));
check("C: two actions, the release is the danger one", acts().length === 2 && acts()[0].textContent === "Cancel" && acts()[1].textContent === "Release the lock" && acts()[1].classList.contains("danger"), acts().map((b) => b.textContent));
press("Cancel"); await sleep(300);
check("C: Cancel posts nothing and leaves the bar", M().flashReleases.length === 0 && shown() && !modalOn(), M().flashReleases.length);
btn().click(); await until(modalOn, 2000); press("Release the lock");
check("C: the release is posted once, with the acknowledgement", await until(() => M().flashReleases.length === 1, 3000) && M().flashReleases[0] && M().flashReleases[0].ack === true, M().flashReleases);
check("C: the bar goes", await until(() => !shown(), 3000));
check("C: and the page says so", toasts().some((t) => /Lock released/.test(t)), toasts());
clearToasts();

/* leg D: a restart in the middle of a flash (recovery), and a record that will not erase */
await lockIs("recovery", LABEL);
check("D: after a restart in the middle the bar is back", shown() && text().includes("An ECU flash did not finish (\"" + LABEL + "\")."), text());
M().flashReleaseKept = true;
btn().click(); await until(modalOn, 2000);
check("D: the dialog says a restart interrupted it", modalText().includes("WiCAN restarted while a script was writing an ECU (\"" + LABEL + "\"). That ECU may not start."), modalText());
press("Release the lock");
check("D: a record that could not be erased gets a dialog, not a passing toast", await until(() => modalOn() && /Released for now/.test(modalText()), 3000), modalText().slice(0, 80));
check("D: with the device's own sentence", /released for this start; the record could not be erased \(ESP_ERR_NVS_NOT_ENOUGH_SPACE\), so the next start locks again/.test(modalText()), modalText());
check("D: no Lock released toast next to it", !toasts().some((t) => /Lock released/.test(t)), toasts());
press("OK"); await sleep(300);
check("D: the bar goes for this start", !shown() && !modalOn());
M().flashReleaseKept = false; clearToasts();

/* leg E: a flash that is being written right now */
await lockIs("committed", LABEL, true);
check("E: while a script writes an ECU the bar says so", shown() && text().includes("A script is writing an ECU (\"" + LABEL + "\")."), text());
check("E: and why the page refuses to save or restart", /Settings cannot be saved and WiCAN cannot be restarted until it ends\./.test(text()), text());
check("E: the warning kind, and no Release", !bar().classList.contains("dead") && !btn());
await lockIs("idle");
check("E: it clears when the flash ends well", !shown());

/* leg F: the lock is gone by the time the owner confirms (a recovery run ended well) */
await lockIs("failed", "");
check("F: a flash without a label reads without brackets", shown() && text().startsWith("An ECU flash did not finish. The vehicle bus is locked"), text().slice(0, 60));
const n0 = M().flashReleases.length;
btn().click(); await until(modalOn, 2000);
M().flashLock = { lock: "idle", commit: "", running: false };
press("Release the lock");
check("F: the device's refusal is shown in its own words", await until(() => toasts().some((t) => /Not released: nothing to release/.test(t)), 3000), toasts());
check("F: and the bar follows the device", await until(() => !shown(), 3000) && M().flashReleases.length === n0 + 1);
clearToasts();

/* leg G: a label is text, never markup */
await lockIs("failed", "<img src=x onerror=boom()>");
check("G: a label with markup in it is shown as text", shown() && text().includes("<img src=x onerror=boom()>") && !bar().querySelector("img"), text().slice(0, 80));
btn().click(); await until(modalOn, 2000);
check("G: in the dialog too", modalText().includes("<img src=x onerror=boom()>") && !$("#modal-root img"));
press("Cancel"); await sleep(200);

/* leg H: the device goes away and comes back locked: the page asks at once */
await lockIs("idle");
check("H: idle again before the outage", !shown());
M().offline = true;
check("H: the page notices the device is out of reach", await until(() => $("#offline").style.display === "flex", 9000));
M().flashLock = { lock: "recovery", commit: LABEL, running: false };
const t1 = Date.now();
M().offline = false;
check("H: back online the bar is there within 6 s, not at the next 30 s read", await until(shown, 6000), Math.round((Date.now() - t1) / 100) / 10 + " s");
await lockIs("idle");

/* leg I: a device without the route */
await lockIs(null);
check("I: a device without the route shows no bar", !shown());
await lockIs("failed", LABEL); await lockIs(null);
check("I: and a bar that was up comes down when the route stops answering", !shown());

check("no page errors", errs.length === 0, errs.slice(0, 2));
console.log(fails ? fails + " check(s) FAILED" : "FLASH LOCK PROBE PASS");
process.exit(fails ? 1 : 0);
