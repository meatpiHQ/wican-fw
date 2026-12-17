/* Probe (2026-12-15): the Status LED page (web/led.js, an on-demand chunk).
   The live preview (a swatch animated to the LED's colour and mode, and why),
   the status rows as cards (the one that holds is highlighted; a condition in
   words; the colour, the mode, Try it, up / down / delete), the condition
   editor (the statuses come from GET /api/events/status, so a status an
   add-on registers shows on its own; Advanced edits the raw `when`), Add row (at most
   8, above a last "always" row), Restore defaults, the idle colour, the brightness
   (2026-12-16) and the
   status switch, Save (the firmware's refusal sentence appears at the row it
   names) and the edits staged for Submit. Runs over the mock API:
   `python make_preview.py --fresh && node probe_led.mjs`
   -> `LED PROBE PASS`. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const errs = [];
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
const dom = new JSDOM(html, {
  runScripts: "dangerously", url: "http://wican.local/#/status",
  pretendToBeVisual: true, virtualConsole: vc,
  beforeParse(w) {
    w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
    w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
    if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
  },
});
const w = dom.window, d = () => w.document;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const $ = (sel, r) => (r || d()).querySelector(sel), $$ = (sel, r) => [...(r || d()).querySelectorAll(sel)];
const btn = (txt, root) => [...(root || d()).querySelectorAll("button")].find((b) => b.textContent.trim() === txt);
const fire = (el, type) => el.dispatchEvent(new w.Event(type, { bubbles: true }));
const modalBtn = (re) => [...d().querySelectorAll("#modal-root .acts button")].find((b) => re.test(b.textContent));
const rows = () => $$("#view .led-row");
const names = () => rows().map((r) => $(".nm", r).value);
const sum = (i) => $(".led-sum", rows()[i]).textContent;
const staged = () => w.eval("store.pending.get('led_manager')");
const live = () => $("#view .led-live");

await sleep(1200);
/* the preview's settings come from the C tables and the extractor leaves an array of free-form rows
   empty: the device's defaults (led_manager_settings.c) are put in here, then the page is opened */
const W = (id, on) => ({ value: "${status." + id + "}", op: "==", val: on });
w.__mockSettings.led_manager.values.status = [
  { name: "Online", when: [W("wifi", true), W("vpn", true)], r: 0, g: 255, b: 0, mode: "solid" },
  { name: "Wi-Fi, no VPN", when: [W("wifi", true)], r: 255, g: 100, b: 0, mode: "blink_slow" },
  { name: "USB device", when: [W("usb", true)], r: 0, g: 255, b: 0, mode: "blink_slow" },
  { name: "Offline", when: [], r: 255, g: 0, b: 0, mode: "blink_fast" }];
w.location.hash = "#/led";
await sleep(1500);
check("Status LED is in the DEVICE group of the nav", $$("#menu .nav-btn").some((b) => b.textContent.trim() === "Status LED"));
check("the page loaded (the chunk is inlined)", rows().length === 4, rows().length);
check("the defaults, in order", names().join("|") === "Online|Wi-Fi, no VPN|USB device|Offline", names());

/* the live preview */
check("preview: the swatch shows the LED's mode and colour", $(".led-sw.big", live()).classList.contains("m-blink_slow")
  && $(".led-sw.big", live()).style.getPropertyValue("--c") === "rgb(255,100,0)", $(".led-sw.big", live()).outerHTML);
check("preview: why = the status row and its name", /Status row 2 - Wi-Fi, no VPN/.test(live().textContent), live().textContent);
check("the row that holds is highlighted, the others are not", rows().map((r) => r.classList.contains("on")).join() === "false,true,false,false");

/* the rows in words, the editor lists the statuses the firmware serves */
check("row 1 in words", sum(0) === "Wi-Fi connected is on and VPN connected is on", sum(0));
check("row 4 is always", /^Always/.test(sum(3)), sum(3));
const opts = $$(".led-cl select", rows()[0])[0] ? $$(".led-cl select", rows()[0])[0].options : [];
check("an add-on status (Radio ready) is offered, from the API", [...opts].some((o) => o.textContent === "Radio ready"), [...opts].map((o) => o.textContent));

/* Try it */
btn("Try it", rows()[1]).click(); await sleep(200);
const tries = w.__mockState.ledTries || [];
check("Try it posts the row's colour and mode for 5 s", tries.length === 1 && tries[0].r === 255 && tries[0].g === 100 && tries[0].mode === "blink_slow" && tries[0].seconds === 5, tries);
check("the page says it is showing", !!btn("Showing for 5 s...", rows()[1]));
await sleep(5600);
check("Try it comes back after 5 s", !!btn("Try it", rows()[1]), rows()[1] && [...rows()[1].querySelectorAll("button")].map(b=>b.textContent));

/* edit a colour: staged for Submit, unsaved chip */
const col = $("input[type=color]", rows()[0]);
col.value = "#102030"; fire(col, "input");
check("a colour edit is staged for Submit", staged() && staged().status[0].r === 16 && staged().status[0].g === 32 && staged().status[0].b === 48, staged() && staged().status[0]);
check("the unsaved chip shows", $("#view .chip.warn").style.display !== "none");

/* reorder and delete */
$$("button[title='Move down']", rows()[0])[0].click(); await sleep(50);
check("down moves a row", names().join("|") === "Wi-Fi, no VPN|Online|USB device|Offline", names());
$$("button[title='Move up']", rows()[1])[0].click(); await sleep(50);
check("up moves it back", names()[0] === "Online");
$$("button[title='Delete this row']", rows()[2])[0].click(); await sleep(50);
modalBtn(/Continue/).click(); await sleep(100);
check("delete (confirmed) removes the row", names().join("|") === "Online|Wi-Fi, no VPN|Offline", names());

/* add rows: above the always row, at most 8 */
btn("Add row").click();
check("a new row goes above the always row", names().join("|") === "Online|Wi-Fi, no VPN|New row|Offline", names());
for (let i = 0; i < 6; i++) btn("Add row").click();
check("at most 8 rows", rows().length === 8 && btn("Add row").disabled, rows().length);

/* Restore defaults */
btn("Restore defaults").click(); await sleep(50);
modalBtn(/Continue/).click(); await sleep(100);
check("Restore defaults puts the four rows back", names().join("|") === "Online|Wi-Fi, no VPN|USB device|Offline", names());

/* the condition editor */
const r4 = () => rows()[3];
btn("Add condition", r4()).click(); await sleep(50);
const sels = $$(".led-cl select", r4());
sels[0].value = "radio"; fire(sels[0], "change"); sels[1].value = "off"; fire(sels[1], "change");
check("a condition on radio is off is written as the rule's when",
  JSON.stringify(staged().status[3].when) === JSON.stringify([{ value: "${status.radio}", op: "==", val: false }]), staged() && staged().status[3].when);
check("and read back in words", /Radio ready is off/.test(sum(3)), sum(3));

/* Advanced: the raw when, with the parse error inline */
btn("Advanced", rows()[2]).click(); await sleep(50);
let ta = $("textarea", rows()[2]);
check("Advanced shows the raw JSON", ta && /status\.usb/.test(ta.value), ta && ta.value);
ta.value = "[{"; fire(ta, "input");
check("a broken JSON is shown inline and not staged", /Not valid/.test(rows()[2].textContent));
ta.value = JSON.stringify([{ x: 1 }]); fire(ta, "input");
check("a custom condition reads as custom", /custom/i.test(sum(2)), sum(2));

/* Save: the firmware's refusal sentence appears at its row */
btn("Save").click(); await sleep(300);
check("the refusal names the row and is shown at that row", /status row 3 \(USB device\): when: condition 1: no "value"/.test(rows()[2].textContent) && rows()[2].classList.contains("bad"), rows()[2].textContent.slice(-120));
ta = $("textarea", rows()[2]);
ta.value = JSON.stringify([{ value: "${status.usb}", op: "==", val: true }]); fire(ta, "input");
btn("Save").click(); await sleep(300);
const put = w.__mockState.lastPut;
check("Save PUTs the whole led_manager object", put && put.component === "led_manager" && put.body.status.length === 4 && put.body.idle_g === 204 && put.body.cli === true, put && Object.keys(put.body));
check("and stages it for Submit Changes", !!staged());

/* the idle colour and the switch */
const idle = $("#view .led-idle input[type=color]");
check("the idle colour is shown", idle.value === "#00ccff", idle.value);
const sw = $("#view .led-idle input[type=checkbox]");
check("the status table is off by default (opt-in, 2026-12-15)", sw.checked === false);
check("the switch sits above the rows, with its explanation", !!(sw.compareDocumentPosition(rows()[0]) & 4) && /Off by default/.test($("#view").textContent), "");
sw.checked = true; fire(sw, "change");
check("the status switch is staged", staged().status_enabled === true);

/* the global brightness (2026-12-16): a slider and a number box near the idle colour,
   staged and saved with the other LED settings */
const brR = $("#view input[type=range][aria-label='LED brightness']");
const brN = $("#view input[type=number][aria-label='LED brightness in percent']");
check("brightness: the slider and the number box render, 1..100, at 100 (the mock's value)",
  !!brR && !!brN && brR.min === "1" && brR.max === "100" && brN.min === "1" && brN.max === "100" && brR.value === "100" && brN.value === "100",
  brR && brN && [brR.min, brR.max, brR.value, brN.value]);
check("brightness: it sits in the idle colour card, after the colour and the mode",
  !!(idle.compareDocumentPosition(brR) & 4) && brR.closest(".card, section, .sec") === idle.closest(".card, section, .sec")
  && /Brightness/.test(brR.closest("label").textContent), "");
brR.value = "40"; fire(brR, "input");
check("brightness: the slider stages it and moves the number box", staged().brightness === 40 && brN.value === "40", [staged().brightness, brN.value]);
brN.value = "55"; fire(brN, "change");
check("brightness: the number box stages it and moves the slider", staged().brightness === 55 && brR.value === "55", [staged().brightness, brR.value]);
brN.value = "0"; fire(brN, "change");
check("brightness: 0 is not taken (stays 55, the box goes back)", staged().brightness === 55 && brN.value === "55", [staged().brightness, brN.value]);
brN.value = "101"; fire(brN, "change");
check("brightness: 101 is not taken", staged().brightness === 55 && brN.value === "55" && brR.value === "55", [staged().brightness, brN.value]);
btn("Save").click(); await sleep(300);
check("brightness: Save PUTs it with the other LED settings", w.__mockState.lastPut && w.__mockState.lastPut.component === "led_manager"
  && w.__mockState.lastPut.body.brightness === 55 && w.__mockState.lastPut.body.idle_g === 204, w.__mockState.lastPut && w.__mockState.lastPut.body.brightness);
check("brightness: the device keeps it", w.__mockSettings.led_manager.values.brightness === 55, w.__mockSettings.led_manager.values.brightness);
check("brightness: the page explains it (reboot, unscaled colours)", /dims every colour/.test($("#view").textContent) && /not the dimmed ones/.test($("#view").textContent), "");

/* the poll: an alert, the firmware update, the LED off, a row's parse error */
w.__mockLed = { led: { priority: "alert", mode: "solid", r: 255, g: 0, b: 0, status: { enabled: true, row: 1, name: "Wi-Fi, no VPN", error_rows: [] } } };
await sleep(2300);
check("an alert is said to be a rule or script, over the status", /Alert set by a rule or script \(over the status\)/.test(live().textContent), live().textContent);
w.__mockLed = { led: { priority: "critical", mode: "blink_fast", r: 255, g: 0, b: 0, status: { enabled: true, row: -1, name: "", error_rows: [] } } };
await sleep(2300);
check("the firmware update is named", /Updating firmware/.test(live().textContent), live().textContent);
w.__mockLed = { led: { priority: "idle", mode: "solid", r: 0, g: 204, b: 255, status: { enabled: true, row: -1, name: "", error_rows: [{ row: 2, error: "condition 1: no \"value\"" }] } } };
await sleep(2300);
check("idle: no row matches, and the row that cannot be read says so", /Idle colour \(no status row matches\)/.test(live().textContent) && /could not be read/.test(rows()[2].textContent), live().textContent);
w.__mockLed = { led: { priority: "idle", mode: "solid", r: 0, g: 204, b: 255, status: { enabled: false, row: -1, name: "", error_rows: [] } } };
await sleep(2300);
check("table off: the preview says the idle colour is shown", /Status table off: idle colour shown/.test(live().textContent), live().textContent);
w.__mockLed = { led: { priority: null } };
await sleep(2300);
check("the LED not running is said", /not running/.test(live().textContent), live().textContent);

/* leaving with staged edits asks first (the app's own guard) */
check("no script errors", errs.length === 0, errs.slice(0, 3));
console.log(fails ? "LED PROBE FAIL (" + fails + ")" : "LED PROBE PASS");
w.close();
process.exit(fails ? 1 : 0);
