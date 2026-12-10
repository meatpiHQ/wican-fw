/* Probe (2026-12-10, Ali): alerts and rules while WiCAN sleeps.
   Power Saving: the switch "Warn me when the battery is low" (off by default) and its
   level, shown with sleep mode off too; the time between two wakes and the voltage for
   waking the car behind Show advanced; a flag for every rule that runs asleep; the
   battery protection's note on Power Saving and on Status.
   The rule editor: an action's `asleep` class (/api/events/actions) decides what the
   editor offers: nothing (class no), one switch (local, net), a second switch "May
   wake the car" that a car action needs (car). The warning line shows at the switch,
   the detail in an info bubble.
   The bar under the header in a short wake: "sleeps again once it is sent", a hold
   makes it a normal wake. The wake reason `alert_wake` reads in plain words.
   Prints SLEEP RULES PROBE PASS. Runs over the mock API. */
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
  runScripts: "dangerously", url: "http://wican.local/#/power",
  pretendToBeVisual: true, virtualConsole: vc,
  beforeParse(w) {
    w.__mockPreset = { apDefaultPassword: false };
    w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
    w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
    w.Element.prototype.scrollIntoView = () => {};
    if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
  },
});
const w = dom.window, d = () => w.document;
w.addEventListener("error", (e) => errs.push("window.onerror: " + e.message));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const $ = (s) => d().querySelector(s), $$ = (s) => [...d().querySelectorAll(s)];
const M = () => w.__mockState;
const fire = (el, type) => el.dispatchEvent(new w.Event(type, { bubbles: true }));
const nav = (hash) => { w.location.hash = hash; w.dispatchEvent(new w.Event("hashchange")); };
/* leaving a page with staged edits asks first: the probe discards them */
const leave = async (hash) => { nav(hash); await sleep(250);
  const b = [...d().querySelectorAll("#modal-root .acts button")].find((x) => /Discard/.test(x.textContent)); if (b) { b.click(); await sleep(250); } };
const until = async (fn, ms) => { const t = Date.now(); while (Date.now() - t < ms) { if (fn()) return true; await sleep(150); } return !!fn(); };
const row = (k) => $('#view .frow[data-key="' + k + '"]');
const shown = (el) => !!el && el.style.display !== "none";
const toggle = (k) => { const i = row(k).querySelector('input[type="checkbox"]'); i.checked = !i.checked; fire(i, "change"); };
const label = (k) => (row(k).querySelector("label") || {}).textContent || "";
const banners = (re) => $$("#view .banner").filter((b) => re.test(b.textContent));
const getJ = async (u) => (await w.fetch(u)).json();
const putJ = (u, v) => w.fetch(u, { method: "PUT", body: JSON.stringify(v) });

/* ---- Power Saving: the battery warning ---- */
await sleep(1500);
check("the switch is there, named as Ali named it, and off by default",
  shown(row("batt_alert")) && /Warn me when the battery is low/.test(label("batt_alert")) && !row("batt_alert").querySelector("input").checked, label("batt_alert"));
check("its level stays hidden while the switch is off", !shown(row("batt_alert_mv")));
check("the help says what it costs and that it is off by default", /wakes for a moment/.test(row("batt_alert").textContent) && /Off by default/.test(row("batt_alert").textContent));
toggle("batt_alert"); await sleep(80);
check("switched on: the level shows, in volts, at 12.1", shown(row("batt_alert_mv")) && /Warn below \(V\)/.test(label("batt_alert_mv")) && /12\.1/.test(row("batt_alert_mv").textContent + (row("batt_alert_mv").querySelector("input") || {}).value),
  (row("batt_alert_mv").querySelector("input") || {}).value);
check("the time between two wakes and the car's voltage are advanced rows", !shown(row("wake_gap_min")) && !shown(row("car_wake_mv")));
const adv = $$("#view button").find((b) => /Show advanced/.test(b.textContent));
adv.click(); await sleep(60);
check("Show advanced reveals them with plain labels", shown(row("wake_gap_min")) && shown(row("car_wake_mv")) &&
  /Between two wakes to send \(min\)/.test(label("wake_gap_min")) && /Wake the car only above \(V\)/.test(label("car_wake_mv")), [label("wake_gap_min"), label("car_wake_mv")]);
check("the periodic wake-up's interval still follows its own switch", !shown(row("wakeup_interval_min")));
toggle("enabled"); await sleep(80);
check("sleep mode off: the battery warning stays, the sleep rows go", shown(row("batt_alert")) && shown(row("batt_alert_mv")) && !shown(row("sleep_mv")) && !shown(row("wake_gap_min")));
toggle("enabled"); await sleep(80);
check("no flag while no rule runs asleep and the protection has not acted", banners(/while WiCAN sleeps/).length === 0 && banners(/battery protection acted/).length === 0);

/* ---- the protection's note, on Power Saving and on Status ---- */
M().protect = { active: true, volts: 11.86, time: 1796900000, count: 1 }; M().batteryLow = true;
await leave("#/status"); await sleep(900);
check("Status shows the note with the reading", await until(() => banners(/battery protection acted/).length === 1, 3000) && /11\.86 V/.test(banners(/battery protection acted/)[0].textContent),
  (banners(/battery protection acted/)[0] || {}).textContent);
nav("#/power"); await sleep(900);
check("Power Saving shows it too, and when it goes away", banners(/battery protection acted/).length === 1 && /back at the wake-up voltage/.test(banners(/battery protection acted/)[0].textContent));
check("the low-battery warning is a chip on the card", $$("#view .chip, #view .badge").some((c) => /battery low/.test(c.textContent)));
check("no line about a last warning while the device has no record of one", !/Last low-battery warning/.test($("#view").textContent));
M().protect = null; M().batteryLow = false; M().batteryLowLast = { volts: 12.05, time: 1796900000 };
await leave("#/status"); await sleep(600); nav("#/power"); await sleep(900);
check("the last warning stays on Power Saving after the battery is back, with its reading and its time",
  /Last low-battery warning: 12\.05 V on /.test($("#view").textContent) && !$$("#view .chip, #view .badge").some((c) => /battery low/.test(c.textContent)),
  (/Last low-battery warning: [0-9.]+ V/.exec($("#view").textContent) || [])[0]);
M().batteryLowLast = null;

/* ---- the rule editor ---- */
nav("#/events/rules"); await sleep(1200);
const modalEl = () => $("#modal-root");
const mtext = () => (modalEl() || {}).textContent || "";
const lab = (re) => [...modalEl().querySelectorAll(".rb-grid > label")].find((l) => re.test(l.textContent.trim()));
const ctl = (re) => { const l = lab(re); return l && l.nextElementSibling.querySelector("select, input, textarea"); };
const setSel = (el, v) => { el.value = v; el.dispatchEvent(new w.Event("change")); };
const btn = (re, root) => [...(root || d()).querySelectorAll("button")].find((b) => re.test(b.textContent));
const sw = (re) => { const l = lab(re); return l && l.nextElementSibling.querySelector('input[type="checkbox"]'); };
const flip = async (re) => { const i = sw(re); i.checked = !i.checked; fire(i, "change"); await sleep(80); };

btn(/Add Rule/).click(); await sleep(200);
check("the builder opens", /Add rule/.test(mtext()) && !!ctl(/^Trigger/) && !!ctl(/^Action/));
check("the two battery events are triggers in plain words", [...ctl(/^Trigger/).options].some((o) => o.value === "batt_low" && /battery is low/.test(o.textContent)) &&
  [...ctl(/^Trigger/).options].some((o) => o.value === "batt_protect" && /battery protection acts/.test(o.textContent)));
setSel(ctl(/^Trigger/), "batt_low"); await sleep(80);
setSel(ctl(/^Action/), "enable"); await sleep(80);
check("an action that cannot run asleep offers no switch", !lab(/^Asleep/));
setSel(ctl(/^Action/), "note"); await sleep(80);
check("a local action offers the switch, off", !!sw(/^Asleep/) && !sw(/^Asleep/).checked && /Does not run while WiCAN sleeps/.test(mtext()));
await flip(/^Asleep/);
check("local, switched on: no battery warning line, no car switch", /Runs while WiCAN sleeps/.test(mtext()) && !/every wake uses the car's battery/.test(mtext()) && !lab(/^Car/));
setSel(ctl(/^Action/), "mqtt"); await sleep(80);
check("the choice survives a change to an action that may also run asleep", sw(/^Asleep/).checked);
check("an action that sends shows the warning line at the switch", /WiCAN wakes for a moment each time, and every wake uses the car's battery\./.test(mtext()) && !lab(/^Car/));
const ib = lab(/^Asleep/).querySelector("button.ibtn");
ib.click(); await sleep(60);
const bub = $(".ibubble");
check("the detail is in an info bubble: the wake, the gap, the floor, what is kept", !!bub && /under a minute/.test(bub.textContent) && /11\.9 V/.test(bub.textContent) && /kept for the next wake/.test(bub.textContent), bub && bub.textContent.slice(0, 60));
ib.click(); await sleep(40);
btn(/Edit as JSON/, modalEl()).click(); await sleep(80);
check("the stored rule carries asleep and nothing about the car", /"asleep": true/.test(modalEl().querySelector("textarea").value) && !/wake_car/.test(modalEl().querySelector("textarea").value));
btn(/Back to the form/, modalEl()).click(); await sleep(80);

setSel(ctl(/^Action/), "obd"); await sleep(80);
check("an action that reaches the car offers the second switch, off", sw(/^Asleep/).checked && !!sw(/^Car/) && !sw(/^Car/).checked && /May not wake the car/.test(mtext()));
check("with the stronger warning", /A woken car can use far more battery than WiCAN does\./.test(mtext()));
ctl(/^Name/).value = "sleep_obd"; fire(ctl(/^Name/), "change"); await sleep(40);
btn(/^Add rule$/, modalEl()).click(); await sleep(150);
check("without May wake the car the rule is not taken", !!modalEl().querySelector(".modal") && /turn on May wake the car/.test(d().body.textContent));
await flip(/^Car/);
btn(/^Add rule$/, modalEl()).click(); await sleep(200);
const rl = () => $$(".rl-row").find((r) => /sleep_obd/.test(r.querySelector(".rl-t").textContent));
check("with it the rule is staged, and its line says so", !modalEl().querySelector(".modal") && !!rl() && /· asleep, may wake the car/.test(rl().querySelector(".rl-t").textContent), rl() && rl().querySelector(".rl-t").textContent);
check("the rule's sentence names the trigger", !!rl() && /When the battery is low/.test(rl().textContent));

/* an action change away from the car drops the car's key, one to a class-no action drops both */
rl().querySelector('.rl-acts button[title="Edit"]').click(); await sleep(200);
setSel(ctl(/^Action/), "http"); await sleep(80);
btn(/Edit as JSON/, modalEl()).click(); await sleep(80);
check("car to net: asleep stays, wake_car goes", /"asleep": true/.test(modalEl().querySelector("textarea").value) && !/wake_car/.test(modalEl().querySelector("textarea").value));
btn(/Back to the form/, modalEl()).click(); await sleep(80);
setSel(ctl(/^Action/), "enable"); await sleep(80);
btn(/Edit as JSON/, modalEl()).click(); await sleep(80);
check("to an action that cannot run asleep: both go", !/asleep|wake_car/.test(modalEl().querySelector("textarea").value));
btn(/Back to the form/, modalEl()).click(); await sleep(80);
btn(/^Cancel$/, modalEl()).click(); await sleep(150);

/* ---- the flag on Power Saving for what the user switched on ---- */
const ev = await getJ("/api/settings/event_manager");
ev.rules = (ev.rules || []).concat([{ name: "sleep_obd", on: "battery.low", do: "obd.request", with: { cmd: "010C" }, asleep: true, wake_car: true },
  { name: "sleep_note", on: "battery.protect", do: "mqtt.publish", with: { topic: "~/events", payload: "protect" }, asleep: true },
  { name: "sleep_off", enabled: false, on: "battery.low", do: "log.note", with: { message: "x" }, asleep: true }]);
await putJ("/api/settings/event_manager", ev);
await leave("#/power"); await sleep(1000);
const flag = banners(/while WiCAN sleeps/)[0];
check("Power Saving flags the rules that run asleep, by name, with the car and the cost",
  !!flag && /2 rules run while WiCAN sleeps/.test(flag.textContent) && /sleep_obd, sleep_note/.test(flag.textContent) && !/sleep_off/.test(flag.textContent) &&
  /may wake the car/.test(flag.textContent) && /every wake uses the car's battery/.test(flag.textContent) && (flag.querySelector("a") || {}).hash === "#/events/rules", flag && flag.textContent.slice(0, 90));

/* ---- the bar in a short wake ---- */
const bar = () => $("#sleepbar");
const barOn = () => !!bar() && !bar().hidden;
M().shortWake = true;
check("a short wake shows the bar", await until(barOn, 4500), bar() && bar().textContent.slice(0, 60));
check("it says why the unit is up and that it sleeps again", /Going to sleep in 0:\d\d\./.test(bar().textContent) && /woke only to send a message and sleeps again once it is sent/.test(bar().textContent), bar().textContent);
check("no dialog pops up over it", !modalEl().querySelector(".modal"));
const hold = bar().querySelector(".sb-hold");
check("the button offers to keep it awake", !!hold && !hold.hidden && hold.textContent === "Keep awake");
hold.click();
check("a press makes it a normal wake: the bar goes", await until(() => !barOn(), 4500) && M().shortWake === false);

/* ---- the wake reason ---- */
const src = readFileSync(join(here, "preview.html"), "utf-8");
check("the wake reason alert_wake reads in plain words", /alert_wake:"Short wake from sleep to send a battery warning or a rule's message"/.test(src));

check("no script errors", errs.length === 0, errs.slice(0, 3));
console.log(fails === 0 ? "SLEEP RULES PROBE PASS" : "SLEEP RULES PROBE FAIL (" + fails + ")");
setTimeout(() => process.exit(fails ? 1 : 0), 100);
