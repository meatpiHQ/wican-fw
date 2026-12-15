/* Probe (2026-12-15): Share on Automate > Parameters > Vehicle Specific, over the mock.

   A user's request: the profile that was edited on the unit as a file that is ready for
   a pull request. Ali chose the mock-up's option B: check, then download. The dialog is
   the on-demand chunk web/share.js; it saves one file in the form the public list's
   sources have ({pid, pid_init, parameters:{NAME:"expression"}}), and params.json with
   the new entries when a name is new. Scenes:
     A  the bZ4X as published plus five hand-made parameters: what the dialog says, the
        two things to settle (a name the list does not know, a unit that is not the
        list's), nothing chosen by itself, Download locked until both are settled; the
        file; not one request to the device, the table on the page untouched
     B  the same name kept as a new one: name, description, unit and class; params.json
        is the list's own text plus that entry; the wrong entries are refused
     C  everything on the Custom tab, the cells named Cell1 to Cell96 in mV: ticked by
        itself, the 96 are ONE item and become HV_C_V_001 to 096, the unit follows
     D  what travels with a custom PID (the tab's init, the RX ID as ATCRA), a PID and a
        filter of the vehicle, and what stays behind and is named (switched off, a J1939
        group, a filter on another bus, a multiplexed signal)
     E  without the internet: said so, the file can be saved, Try again checks
     F  what only the page can settle: a name twice, an empty expression, filters alone;
        the vehicle's name; a published name without a colon is taken as it is
     G  the units one by one (PAGES.__share.convert)
     H  the round trip: the saved file, built as main's cars.js builds the list, read by
        the page's own importer, gives the rows the page had
     I  every profile of the list (four here, all of them with --list) picked and shared
        without an edit, its name cut to 63 characters as the device keeps it: nothing to settle and the same profile comes out
   usage: node probe_profile_share.mjs   (after make_preview.py; node >= 20)
     --list <folder>  a checkout of main's vehicle_profiles.json and .vehicle_profiles:
                      the scenes run against the real list
     --out <folder>   the files of scenes A, B, C and D are written there, for main's own
                      `npm run validate` and `npm run build` (testing/probe_profile_share.md) */
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const arg = (n) => { const i = process.argv.indexOf(n); return i > 0 ? process.argv[i + 1] : null; };
const listDir = arg("--list"), outDir = arg("--out");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0, total = 0;
const check = (n, ok, extra) => { total++; console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra).slice(0, 600) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/* ---- the public list the scenes run against ---- */
const P = (description, unit, cls, min, max) => ({ description, settings: { unit, class: cls, ...(min != null ? { min } : {}), ...(max != null ? { max } : {}) } });
const n3 = (i) => String(i).padStart(3, "0");
function ownParams() {
  const o = { HV_A: P("High Voltage Current", "A", "current"), HV_AH_CHARGED: P("Cumulative Charge Current", "Ah", "none", "0", "1000000"), HV_C_DIFF: P("Battery Cell Voltage Deviation", "V", "battery", "0", "4") };
  for (let i = 1; i <= 192; i++) o["HV_C_V_" + n3(i)] = P("Cell Voltage " + n3(i), "V", "battery", "0", "10");
  o.HV_C_V_MAX = P("HV Battery Highest cell voltage", "V", "voltage"); o.HV_C_V_MIN = P("HV Battery Lowest cell voltage", "V", "voltage");
  for (let i = 1; i <= 35; i++) o["HV_T_" + i] = P("HV Battery Temperature " + i, "°C", "temperature");
  Object.assign(o, { HV_V: P("High Voltage Voltage", "V", "voltage"), KWH_CHARGED: P("Total kWh Charged (Cumulative Energy Charged)", "kWh", "energy", "0", "1000000"), LV_V: P("12V Battery Voltage", "V", "voltage"), ODOMETER: P("Odometer", "km", "distance"), SOC: P("State Of Charge", "%", "battery", "0", "100"), SPEED: P("Vehicle Speed", "km/h", "speed") });
  return Object.fromEntries(Object.keys(o).sort().map((k) => [k, o[k]]));
}
const paramsText = listDir ? readFileSync(join(listDir, ".vehicle_profiles", "params.json"), "utf-8").replace(/\r\n/g, "\n") : JSON.stringify(ownParams(), null, 2) + "\n";
const PARAMS = JSON.parse(paramsText);
/* main's cars.js, expand_parameters(): the name's settings are stamped on it */
const expand = (o, where) => Object.entries(o).map(([name, expression]) => { if (!PARAMS[name]) throw new Error(where + ": unknown parameter " + name); return { name, expression, ...PARAMS[name].settings }; });
const cells = {}; for (let i = 1; i <= 96; i++) cells["HV_C_V_" + n3(i)] = "[B" + (2 * i + 3) + ":B" + (2 * i + 4) + "]/13107";
const BZ = { car_model: "Toyota: bZ4X 2022-2025", init: "ATSP6;ATST96;", pids: [
  { pid: "221F5B1", pid_init: "ATSH7D2;ATCRA7DA;", parameters: expand({ SOC: "B4/2.55" }, "bz") },
  { pid: "221F9A2", pid_init: "ATSH7D2;ATCRA7DA;", parameters: expand({ HV_V: "((B7*256)+B9)*0.015625", HV_A: "[S10:S11]*0.1" }, "bz") },
  { pid: "22181A2", pid_init: "ATSH7D2;ATCRA7DA;", parameters: expand(cells, "bz") }] };
const ZOE = { car_model: "Renault Zoe R110/R90", init: "ATSP6;", pids: [{ pid: "222002", pid_init: "ATSH7E4;", parameters: expand({ SOC: "[B4:B5]/50" }, "zoe") }] };
/* a name in two PIDs, as four of the published ones have it: the page's import makes it X_2 */
const EV6 = { car_model: "Kia: EV6 77kWh", init: "ATSP6;", pids: [{ pid: "2201019", pid_init: "ATSH7E4;", parameters: expand({ SOC: "B10/2", HV_C_V_001: "B12/50" }, "ev6") }, { pid: "2201021", pid_init: "ATSH7E4;", parameters: expand({ HV_C_V_001: "B7/50", HV_C_V_002: "B8/50" }, "ev6") }] };
/* a name longer than the 63 characters the device keeps, as the list's MEB profile has it */
const MEB = { car_model: "Audi: EV MEB: ID.3, ID.4, ID.5, ID.6, ID.7, ID.Buzz, Enyaq, Elroq, Q4 E-tron, Cupra Born", init: "ATSP7;", pids: [{ pid: "22028C1", pid_init: "ATSH17FC007B;", parameters: expand({ SOC: "B4/2.5" }, "meb") }] };
const CARS = listDir ? JSON.parse(readFileSync(join(listDir, "vehicle_profiles.json"), "utf-8")).cars : [BZ, ZOE, EV6, MEB];
const bz = CARS.find((c) => c.car_model === BZ.car_model);
const noColon = CARS.find((c) => !/:/.test(c.car_model)).car_model;
const asRow = (p) => ({ name: p.parameters.length === 1 ? p.parameters[0].name : p.pid, cmd: p.pid, init: p.pid_init || "", group: "default", period_ms: 0, type: "specific", parameters: p.parameters.map((x) => ({ ...x })) });
const STD = { name: "Vehicle_Speed", cmd: "010D1", group: "default", period_ms: 1000, type: "std", parameters: [{ name: "Vehicle_Speed", expression: "B3", unit: "km/h", class: "speed" }] };
const SPREAD = { name: "CellSpread", cmd: "221FA01", init: "ATSH7D2;ATCRA7DA;", group: "default", period_ms: 0, type: "specific", parameters: [
  { name: "HV_C_V_MIN", expression: "[B4:B5]/1000", unit: "V" }, { name: "HV_C_V_MAX", expression: "[B6:B7]/1000", unit: "V" }, { name: "HV_C_DIFF", expression: "[B6:B7]-[B4:B5]", unit: "mV" }] };
const COUNT = { name: "CHARGE_COUNT", cmd: "221FA11", init: "ATSH7D2;ATCRA7DA;", group: "default", period_ms: 0, type: "specific", parameters: [{ name: "CHARGE_COUNT", expression: "[B4:B7]/100", unit: "Ah", min: 0 }] };
const OIL = { name: "OilTemp", cmd: "2101AF1", group: "default", period_ms: 2000, type: "custom", parameters: [{ name: "OilTemp", expression: "B4-40", unit: "°C" }] };
const copy = (x) => JSON.parse(JSON.stringify(x));
const conf = (pids, filters) => copy({ version: 1, groups: [{ name: "default", enabled_default: true, period_ms: 1000 }], pids, filters: filters || [] });

const allErrs = [];
async function boot(preset) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const files = [];
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/#/automate/parameters", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = { params: PARAMS, profiles: CARS, ...preset };
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
      w.Element.prototype.scrollIntoView = () => {};
      /* a saved file: the text behind the link that was pressed */
      const texts = {}; let k = 0; const B = w.Blob;
      w.Blob = function (parts, o) { const b = new B(parts, o); b.__text = parts.join(""); return b; };
      w.URL.createObjectURL = (b) => { const u = "blob:share-" + (++k); texts[u] = b.__text; return u; }; w.URL.revokeObjectURL = () => {};
      w.HTMLAnchorElement.prototype.click = function () { files.push({ name: this.getAttribute("download"), text: texts[this.getAttribute("href")] }); };
    },
  });
  const w = dom.window, d = w.document;
  w.addEventListener("error", (e) => errs.push("window.onerror: " + e.message));
  w.addEventListener("unhandledrejection", (e) => errs.push("unhandledrejection: " + (e.reason && e.reason.message || e.reason)));
  const $ = (s, r) => (r || d).querySelector(s), $$ = (s, r) => [...(r || d).querySelectorAll(s)];
  const fire = (el, t) => el.dispatchEvent(new w.Event(t, { bubbles: true }));
  const type = (el, v) => { el.value = v; fire(el, "input"); fire(el, "change"); };
  const sent = [];
  const of = w.fetch; w.fetch = (u, o) => { if (o && o.method && o.method !== "GET") sent.push(o.method + " " + u); return of(u, o); };
  await sleep(2200);
  const tab = $$(".seg button").find((b) => b.textContent === "Vehicle Specific"); if (tab) tab.click();
  await sleep(350);
  const p = { w, d, $, $$, fire, type, sent, files, errs,
    btn: () => $(".vp-share"), dlg: () => $("#modal-root.on .modal"), txt: (s) => { const e = p.dlg() && $(s, p.dlg()); return e ? e.textContent : null; },
    open: async () => { p.btn().click(); await sleep(450); return !!p.dlg(); },
    dl: () => $$("#modal-root .acts button").find((b) => /Download/.test(b.textContent)), status: () => $("#modal-root .acts .help").textContent,
    item: (n) => $$("#modal-root .it").find((e) => e.dataset.name === n || e.dataset.unit === n),
    radio: async (n, re) => { const l = $$("label.opt", p.item(n)).find((x) => re.test(x.textContent)); const r = $("input", l); r.checked = true; fire(r, "change"); await sleep(30); },
    press: async (n, re) => { $$("button", p.item(n)).find((b) => re.test(b.textContent)).click(); await sleep(30); },
    save: async () => { files.length = 0; p.dl().click(); await sleep(700); return files.map((f) => ({ ...f })); },
    out: (name, f) => { if (outDir) { mkdirSync(join(outDir, name), { recursive: true }); for (const x of f) writeFileSync(join(outDir, name, x.name), x.text); } },
    end: () => { allErrs.push(...errs); w.close(); } };
  return p;
}
const bzTable = () => conf([STD, ...bz.pids.map(asRow), SPREAD, COUNT, OIL]);
const bzSet = { vehicle: "Toyota: bZ4X 2022-2025", specific_init: bz.init, specific_enabled: true };
const bzNames = new Set(bz.pids.flatMap((x) => x.parameters.map((y) => y.name)));
/* the real bZ4X may have a Min, a Max or a difference by now: the hand-made rows leave such names out */
SPREAD.parameters = SPREAD.parameters.filter((x) => !bzNames.has(x.name));
const nOwn = SPREAD.parameters.length + 1;
const nPrm = bz.pids.reduce((a, x) => a + x.parameters.length, 0);

/* ================= A ================= */
{
  const p = await boot({ autopidCfg: bzTable(), autopid: bzSet });
  check("A1 Share sits beside Choose profile in the Vehicle profile row", !!p.btn() && p.btn().previousElementSibling.classList.contains("vp-choose"));
  p.sent.length = 0;
  check("A2 the dialog opens on a click", await p.open());
  check("A3 the vehicle's name is filled in, and what the profile does to the published one is said", p.$("#psh-car").value === bz.car_model && p.txt(".hint") === "In the list already. Yours adds " + nOwn + " parameters, changes 0 and leaves out 0.", p.txt(".hint"));
  check("A4 what goes in is counted (the standard PID is not)", p.dlg().textContent.includes((bz.pids.length + 2) + " vehicle-specific PIDs, " + (nPrm + nOwn) + " parameters"));
  check("A5 the custom PID is offered by name and not ticked", !p.$(".psh-custom").checked && /1 custom PID OilTemp/.test(p.dlg().textContent));
  check("A6 two things to settle, Download is locked", p.status() === "2 things to settle" && p.dl().disabled, p.status());
  const it = p.item("CHARGE_COUNT");
  check("A7 the unknown name is an item, with a name of the list as a suggestion and nothing chosen", !!it && p.$("input.mono", it).value === "HV_AH_CHARGED" && !p.$$("input[type=radio]", it).some((r) => r.checked) && /Choose one/.test(it.textContent), it && p.$("input.mono", it).value);
  check("A8 the suggestion's meaning is shown", /Cumulative Charge Current, Ah/.test(it.textContent), it.textContent);
  check("A9 the unit that is not the list's is an item", /HV_C_DIFF is in mV here and in V in the list/.test((p.item("mV>V") || {}).textContent || ""), p.item("mV>V") && p.item("mV>V").textContent);
  await p.radio("CHARGE_COUNT", /Use a name/);
  check("A10 the name chosen: one thing left", p.status() === "1 thing to settle" && /Ready/.test(p.item("CHARGE_COUNT").textContent), p.status());
  await p.press("mV>V", /Convert to V/);
  check("A11 the unit converted: ready, Download is free", p.status() === "Ready" && !p.dl().disabled, p.status());
  const f = await p.save(); p.out("A", f);
  check("A12 one file, named after the vehicle", f.length === 1 && f[0].name === "toyota-bz4x-2022-2025.json", f.map((x) => x.name));
  const j = JSON.parse(f[0].text);
  check("A13 its form: car_model, init, pids and nothing else", same(Object.keys(j), ["car_model", "init", "pids"]) && j.car_model === bz.car_model && j.init === bz.init, [Object.keys(j), j.init]);
  check("A14 the published PIDs go out as they were published", same(j.pids.slice(0, bz.pids.length), bz.pids.map((x) => ({ pid: x.pid, pid_init: x.pid_init, parameters: Object.fromEntries(x.parameters.map((y) => [y.name, y.expression])) }))));
  const wantSpread = Object.fromEntries(SPREAD.parameters.map((x) => [x.name, x.unit === "mV" ? "([B6:B7]-[B4:B5])/1000" : x.expression]));
  check("A15 the hand-made ones: the list's name, the converted expression", same(j.pids[bz.pids.length], { pid: "221FA01", pid_init: "ATSH7D2;ATCRA7DA;", parameters: wantSpread }) && same(j.pids[bz.pids.length + 1].parameters, { HV_AH_CHARGED: "[B4:B7]/100" }), j.pids.slice(bz.pids.length));
  check("A16 what was saved is said, with the link to the folder on GitHub", /Saved toyota-bz4x-2022-2025\.json\. Next: a pull request on GitHub\./.test(p.txt(".banner.info") || "") && /github\.com\/meatpiHQ\/wican-fw\/tree\/main\/vehicle_profiles$/.test(p.$(".banner.info a[target]").href), p.txt(".banner.info"));
  check("A17 the dialog stays open, its other button closes it now", !!p.dlg() && p.$$("#modal-root .acts button").map((b) => b.textContent).join(",") === "Close,Download", p.$$("#modal-root .acts button").map((b) => b.textContent));
  check("A18 nothing was sent to the device", p.sent.length === 0, p.sent);
  const fnd = p.$$(".pidl .pidrow .main input").map((e) => e.value);
  check("A19 the table on the page is untouched", fnd.includes("CHARGE_COUNT") && !p.$$(".chip.warn").some((c) => /Unsaved edits/.test(c.textContent) && c.style.display !== "none"), fnd.slice(0, 8));
  p.type(p.$("#psh-car"), "Toyota: bZ4X 2026");
  check("A20 an edit after the save takes the saved line away, a new car is said to be new", p.$(".banner.info", p.dlg()) === null && /Not in the list yet/.test(p.txt(".hint")), p.txt(".hint"));
  p.end();
}
/* ================= B ================= */
{
  const p = await boot({ autopidCfg: bzTable(), autopid: bzSet });
  await p.open(); await p.press("mV>V", /Convert to V/); await p.radio("CHARGE_COUNT", /Keep it as a new name/);
  const inp = () => p.$$("input:not([type=radio])", p.item("CHARGE_COUNT"));
  check("B1 a new name asks for what it is, its unit and its class", inp().length === 3 && inp()[0].value === "CHARGE_COUNT" && inp()[2].value === "Ah" && !!p.$("select", p.item("CHARGE_COUNT")), inp().map((e) => e.value));
  check("B2 without a description it is not complete", p.dl().disabled && /Not complete/.test(p.item("CHARGE_COUNT").textContent));
  p.type(inp()[1], "Charge put into the battery over its life");
  check("B3 with one it is ready", !p.dl().disabled && p.status() === "Ready", p.status());
  const keep = inp()[0]; p.type(inp()[0], "Charge count");
  check("B4 a name with a space is refused in words, the field is not built again under the cursor", p.dl().disabled && /Letters, digits and _ only/.test(p.item("CHARGE_COUNT").textContent) && keep === inp()[0]);
  p.type(inp()[0], "SOC");
  check("B5 a name the list has is not a new one", p.dl().disabled && /SOC is (in the list|in this profile already)/.test(p.item("CHARGE_COUNT").textContent), p.item("CHARGE_COUNT").textContent);
  p.type(inp()[0], "CHARGE_COUNT");
  const f = await p.save(); p.out("B", f);
  check("B6 two files: the profile and params.json", same(f.map((x) => x.name), ["toyota-bz4x-2022-2025.json", "params.json"]), f.map((x) => x.name));
  const add = JSON.parse(f[1].text);
  check("B7 the new entry: description, unit, class and the limit the row has", same(add.CHARGE_COUNT, { description: "Charge put into the battery over its life", settings: { unit: "Ah", class: "none", min: "0" } }), add.CHARGE_COUNT);
  const entry = JSON.stringify({ CHARGE_COUNT: add.CHARGE_COUNT }, null, 2).split("\n").slice(1, -1).join("\n") + ",\n";
  check("B8 params.json is the list's own text with that entry in its place, not a line more", f[1].text.replace(entry, "") === paramsText && f[1].text.length === paramsText.length + entry.length);
  check("B9 the names stay sorted", same(Object.keys(add), Object.keys(add).slice().sort()));
  check("B10 both files stay as links, for a browser that drops the second one", p.$$(".banner.info a[download]").length === 2);
  p.$(".banner.info .ibtn").click(); await sleep(30);
  check("B11 what goes where is in a bubble", /params\.json replaces the file of that name/.test((p.$(".ibubble") || {}).textContent || ""));
  p.end();
}
/* ================= C ================= */
{
  const mine = []; for (let i = 1; i <= 96; i++) mine.push({ name: "Cell" + i, expression: "[B" + (2 * i + 3) + ":B" + (2 * i + 4) + "]", unit: "mV" });
  const p = await boot({ autopidCfg: conf([STD, { name: "Cells", cmd: "22181A2", init: "ATSH7D2", rxheader: "7DA", group: "default", period_ms: 5000, type: "custom", parameters: mine }]), autopid: { vehicle: "Example: Car 2026", specific_init: "", custom_init: "ATSP6;ATST96" } });
  await p.open();
  check("C1 with everything on the Custom tab its box is ticked, and the vehicle's empty line is not shown", p.$(".psh-custom").checked && p.$(".psh .opt").style.display === "none");
  const it = p.item("Cell#");
  check("C2 96 numbered names are one item", p.$$("#modal-root .it").length === 1 && /Cell1 to Cell96 are 96 names the list does not have/.test(it.textContent), it && it.textContent.slice(0, 120));
  check("C3 the list's cell names are suggested by the unit", p.$("select", it).value === "HV_C_V_" && /HV_C_V_001 to HV_C_V_096 \(Cell Voltage, V\)/.test(it.textContent), p.$("select", it) && [p.$("select", it).value, it.textContent.slice(0, 400)]);
  check("C4 a series too short for 96 is not offered", !/HV_T_/.test(it.textContent));
  await p.radio("Cell#", /Use numbered names/);
  check("C5 the unit follows the new names: one item for all 96", /HV_C_V_001 and 95 more are in mV here and in V in the list/.test((p.item("mV>V") || {}).textContent || ""), p.status());
  await p.press("mV>V", /Convert to V/);
  const f = await p.save(); p.out("C", f); const j = JSON.parse(f[0].text);
  const names = Object.keys(j.pids[0].parameters);
  check("C6 HV_C_V_001 to 096 in order, each converted", names.length === 96 && names[0] === "HV_C_V_001" && names[95] === "HV_C_V_096" && j.pids[0].parameters.HV_C_V_002 === "[B7:B8]/1000", [names[0], names[95], j.pids[0].parameters.HV_C_V_002]);
  check("C7 the tab's init, the PID's own and the RX ID are one chain, each command ended", j.pids[0].pid_init === "ATSP6;ATST96;ATSH7D2;ATCRA7DA;", j.pids[0].pid_init);
  await p.radio("Cell#", /Keep them as new names/);
  const inp = p.$$("input:not([type=radio])", p.item("Cell#")); p.type(inp[1], "Voltage of cell");
  const g = await p.save();
  check("C8 kept as new names: one description, numbered", g.length === 2 && (JSON.parse(g[1].text).CELL7 || {}).description === "Voltage of cell 7" && JSON.parse(g[0].text).pids[0].parameters.CELL7 === "[B17:B18]", g.map((x) => x.name));
  p.end();
}
/* ================= D ================= */
{
  const F = (id, over, prm) => ({ frame_id: id, monitor_ms: 500, period_ms: 0, group: "default", profile: true, parameters: prm || [{ name: "SPEED", expression: "[B4:B5]/98", unit: "km/h" }], ...over });
  const p = await boot({ autopidCfg: conf([
    { name: "SOC", cmd: "221F5B1", init: "ATSH7D2;", group: "default", type: "specific", parameters: [{ name: "SOC", expression: "B4/2.55", unit: "%" }, { name: "SOH", expression: "B5", unit: "%", enabled: false }] },
    { name: "HV_A", cmd: "221F9A2", group: "default", type: "specific", enabled: false, parameters: [{ name: "HV_A", expression: "B5", unit: "A" }] },
    { name: "Ms", cmd: "22F190", init: "ATSH726", bus: "ms", bus_kbps: 125, group: "default", type: "custom", parameters: [{ name: "HV_V", expression: "B6", unit: "" }] },
    { name: "Off", cmd: "22F191", group: "default", type: "custom", enabled: false, parameters: [{ name: "HV_W", expression: "B6", unit: "W" }] },
    { name: "EngineSpeed", cmd: "PGN:F004", group: "default", type: "custom", parameters: [{ name: "EngineSpeed", expression: "(B3+B4*256)*0.125", unit: "rpm" }] }],
    [F(0x284, {}), F(0x1DB, { bus: "sw" }, [{ name: "LV_V", expression: "B1", unit: "V" }]), F(0x18DAF110, { profile: undefined, period_ms: 5000, monitor_ms: 20 }, [{ name: "HV_T_1", expression: "B0-40", unit: "degC" }]),
      F(0x300, { profile: undefined }, [{ name: "HV_T_2", expression: "B0", unit: "°C", mux_expr: "B0", mux_val: 2 }])]),
    autopid: { vehicle: "Example: Car 2026", specific_init: "ATSP6", custom_init: "ATST32;" } });
  await p.open();
  const before = p.dlg().textContent;
  check("D0 before the custom box is ticked only the vehicle's own rows are counted as left out", /Left out: 1 row switched off, 1 parameter switched off, 1 CAN filter on another bus \(the list cannot hold its bus\)\./.test(before), (before.match(/Left out.*?\.(?= |[A-Z]|$)/) || [])[0]);
  const box = p.$(".psh-custom"); box.checked = true; p.fire(box, "change"); await sleep(30);
  const t = p.dlg().textContent;
  check("D1 what stays behind is named", /Left out: 2 rows switched off, 1 J1939 group, 1 parameter switched off, 1 CAN filter on another bus \(the list cannot hold its bus\), 1 CAN filter with a multiplexed signal\./.test(t), (t.match(/Left out.*?signal\./) || [])[0]);
  check("D2 a row without a unit is said to take the list's", /One parameter has no unit here\. The list reads it as: HV_V V\./.test(t));
  check("D3 degC is the list's unit in other letters: nothing to settle", p.status() === "Ready", p.status());
  const f = await p.save(); p.out("D", f); const j = JSON.parse(f[0].text);
  check("D4 a row and a parameter that are switched off stay out", j.pids.length === 2 && same(j.pids[0], { pid: "221F5B1", pid_init: "ATSH7D2;", parameters: { SOC: "B4/2.55" } }), j.pids[0]);
  check("D5 a PID on another bus keeps its bus and goes without the tab's init", same(j.pids[1], { pid: "22F190", pid_init: "ATSH726;", bus: "ms", bus_kbps: 125, parameters: { HV_V: "B6" } }), j.pids[1]);
  check("D6 two filters: the ID in hex, the listen time in the list's bounds, the cycle where there is one", same(j.filters, [{ frame_id: "0x284", monitor_ms: 500, parameters: { SPEED: "[B4:B5]/98" } }, { frame_id: "0x18DAF110", monitor_ms: 50, period_ms: 5000, parameters: { HV_T_1: "B0-40" } }]), j.filters);
  p.end();
}
/* ================= E ================= */
{
  const p = await boot({ autopidCfg: bzTable(), autopid: bzSet, params: null });
  await p.open();
  check("E1 without the list it is said that names and units are not checked", /cannot be read from here, so names and units are not checked/.test(p.txt(".banner.warn") || ""));
  check("E2 the file can be saved all the same, and Ready is not claimed", !p.dl().disabled && p.status() === "Not checked", p.status());
  const f = await p.save(); const j = JSON.parse((f[0] || { text: "{\"pids\":[{\"parameters\":{}}]}" }).text);
  check("E3 names and expressions as they are on the page, one file", f.length === 1 && j.pids[j.pids.length - 1].parameters.CHARGE_COUNT === "[B4:B7]/100");
  p.w.__mockPreset.params = PARAMS;
  p.$$(".banner.warn button", p.dlg()).find((b) => /Try again/.test(b.textContent)).click(); await sleep(300);
  check("E4 Try again reads it and checks", p.status() === "2 things to settle" && !p.$(".banner.warn", p.dlg()), p.status());
  p.end();
}
/* ================= F ================= */
{
  const soc = (over) => ({ name: "SOC", cmd: "221F5B1", init: "", group: "default", type: "specific", parameters: [{ name: "SOC", expression: "B4", unit: "%" }], ...over });
  let p = await boot({ autopidCfg: conf([soc(), soc({ cmd: "221F5B2" })]), autopid: { vehicle: "My car" } });
  await p.open();
  check("F1 a vehicle without a make is asked for one", /Write it as Make: Model/.test(p.txt(".hint")) && p.$("#psh-car").classList.contains("bad"));
  check("F2 a name that is there twice has to be renamed on the page", /SOC is in the table twice/.test(p.dlg().textContent) && p.status() === "2 things to settle" && p.dl().disabled, p.status());
  p.type(p.$("#psh-car"), noColon.toLowerCase());
  check("F3 a published name without a colon is taken as it is", !p.$("#psh-car").classList.contains("bad") && /In the list already/.test(p.txt(".hint")), [noColon, p.txt(".hint")]);
  p.end();
  p = await boot({ autopidCfg: conf([soc({ parameters: [{ name: "SOC", expression: "", unit: "%" }] })]), autopid: { vehicle: "Example: Car" } });
  await p.open();
  check("F4 an empty expression is sent back to the page", /1 parameter has no name or no expression/.test(p.dlg().textContent) && p.dl().disabled);
  p.end();
  p = await boot({ autopidCfg: conf([STD], [{ frame_id: 644, monitor_ms: 500, profile: true, parameters: [{ name: "SPEED", expression: "B0", unit: "km/h" }] }]), autopid: { vehicle: "Example: Car" } });
  await p.open();
  check("F5 filters alone: the list wants a PID", /one PID at least/.test((p.dlg() || {}).textContent || "") && p.dl().disabled);
  p.end();
  p = await boot({ autopidCfg: conf([STD]), autopid: { vehicle: "" } });
  await p.open();
  check("F6 standard PIDs alone: nothing to share, no dialog", !p.dlg() && /Nothing to share/.test(p.d.body.textContent));
  p.end();
  p = await boot({ autopidCfg: conf([soc(), soc({ cmd: "221F5B2", name: "Soc2", parameters: [{ name: "BATTERY_CHARGE", expression: "B4", unit: "%" }] })]), autopid: { vehicle: "Example: Car" } });
  await p.open(); await p.radio("BATTERY_CHARGE", /Use a name/); p.type(p.$("input.mono", p.item("BATTERY_CHARGE")), "SOC");
  check("F7 a name of the list that the profile has already is refused in words", /SOC is in this profile already/.test(p.item("BATTERY_CHARGE").textContent) && p.dl().disabled, p.item("BATTERY_CHARGE").textContent);
  p.type(p.$("input.mono", p.item("BATTERY_CHARGE")), "NOT_THERE");
  const wide = "[B4:B5]+".repeat(11) + "B4"; /* 90 characters: no room for the conversion in 95 */
  const q = await boot({ autopidCfg: conf([soc({ parameters: [{ name: "HV_V", expression: "B4", unit: "mV" }] }), soc({ cmd: "221F5B2", type: "custom", parameters: [{ name: "LV_V", expression: wide, unit: "mV" }] })]), autopid: { vehicle: "Example: Car" } });
  await q.open(); await q.press("mV>V", /Convert to V/); const first = q.status();
  const cb = q.$(".psh-custom"); cb.checked = true; q.fire(cb, "change"); await sleep(30);
  check("F9 a custom PID that cannot be converted takes the choice back and says why", first === "Ready" && q.status() === "1 thing to settle" && /This page cannot convert mV to V/.test(q.item("mV>V").textContent) && !q.$$("button", q.item("mV>V")).some((b) => /Convert/.test(b.textContent)), [first, q.status()]);
  q.end();
  check("F8 so is one the list does not have", /NOT_THERE is not in the list/.test(p.item("BATTERY_CHARGE").textContent) && p.dl().disabled, p.item("BATTERY_CHARGE").textContent);
  p.end();
}
/* ================= G + H ================= */
{
  const p = await boot({ autopidCfg: bzTable(), autopid: bzSet });
  await p.open();
  const c = p.w.eval("PAGES.__share.convert");
  const T = [["[B4:B5]", "mV", "V", "[B4:B5]/1000"], ["B4", "kW", "W", "B4*1000"], ["B4+B5", "kW", "W", "(B4+B5)*1000"], ["B4-40", "°F", "°C", "((B4-40)-32)/1.8"], ["B4", "degC", "°F", "B4*1.8+32"],
    ["B4", "mi", "km", "B4*1.609344"], ["B4", "psi", "kPa", "B4*6.894757"], ["[S4:S5]", "bar", "kPa", "[S4:S5]*100"], ["B4", "kPa", "psi", "B4*0.1450377"], ["B4", "min", "hours", "B4/60"],
    ["B4", "V", "A", null], ["B4", "flaps", "V", null], ["", "mV", "V", null], ["B4+".repeat(31) + "B4", "mV", "V", null]];
  const bad = T.filter(([e, f, t, want]) => c(e, f, t) !== want).map(([e, f, t, want]) => [e.slice(0, 12), f, t, want, c(e, f, t)]);
  check("G1 the units one by one, and null where this page cannot", bad.length === 0, bad);
  await p.radio("CHARGE_COUNT", /Use a name/); await p.press("mV>V", /Convert to V/);
  const j = JSON.parse((await p.save())[0].text);
  const built = { ...j, pids: j.pids.map((x) => ({ ...x, parameters: expand(x.parameters, x.pid) })) };
  const back = p.w.eval("profileToPids")(built, [], []);
  const slim = (a) => a.map((x) => ({ cmd: x.cmd, init: x.init, prm: x.parameters.map((y) => [y.name, y.expression]) }));
  const want = slim([...bz.pids.map(asRow), SPREAD, COUNT]);
  for (const y of want[want.length - 2].prm) if (y[0] === "HV_C_DIFF") y[1] = "([B6:B7]-[B4:B5])/1000";
  want[want.length - 1].prm[0][0] = "HV_AH_CHARGED";
  const got = slim(copy(back.pids));
  check("H1 built as main builds it and imported again: the page's rows, nothing renamed", same(got, want) && back.renamed.length === 0, same(got, want) ? undefined : [got.slice(-2), want.slice(-2), back.renamed]);
  /* ================= I ================= */
  p.$$("#modal-root .acts button").find((b) => /Close/.test(b.textContent)).click(); await sleep(350);
  const imp = p.w.eval("profileToPids"), share = p.w.eval("PAGES.__share"), off = [];
  const prm = (a) => a.map((y) => [y.name, String(y.expression).trim()]);
  const plain = (c) => JSON.stringify({ car_model: c.car_model, init: c.init || "",
    pids: c.pids.map((x) => ({ pid: x.pid, pid_init: x.pid_init || "", bus: x.bus || c.bus || "", prm: prm(x.parameters) })),
    filters: (c.filters || []).map((x) => ({ id: Number(x.frame_id), listen: x.monitor_ms || 1000, every: x.period_ms || 0, prm: prm(x.parameters) })) });
  const list = (o) => ({ ...o, parameters: Object.entries(o.parameters).map(([name, expression]) => ({ name, expression })) });
  for (const car of CARS) {
    const t = imp(copy(car), [], []);
    const dlg = share.open({ name: car.car_model.slice(0, 63), init: car.init, customInit: "", pids: t.pids, customPids: [], filters: t.filters, customFilters: [], cars: async () => CARS });
    await sleep(60);
    const hint = p.txt(".hint"); let diff = "";
    if (p.dl().disabled) diff = "locked: " + p.$$("#modal-root .it").map((e) => e.textContent.slice(0, 90)).join(" / ");
    else {
      p.files.length = 0; p.dl().click(); await sleep(15);
      const g = JSON.parse(p.files[0].text), a = plain({ ...g, pids: g.pids.map(list), filters: (g.filters || []).map(list) }), b = plain(car);
      if (a !== b) { let i = 0; while (a[i] === b[i]) i++; diff = "saved " + a.slice(Math.max(0, i - 40), i + 50) + " <> listed " + b.slice(Math.max(0, i - 40), i + 50); }
      else if (hint !== "In the list already, and yours is the same.") diff = hint; }
    if (diff) off.push([car.car_model, diff]);
    dlg.close(); await sleep(10); }
  check("I1 every profile of the list comes out as it went in (" + CARS.length + ")", off.length === 0);
  for (const o of off) console.log("      " + JSON.stringify(o).slice(0, 420));
  /* the list has HV_C_V_001 twice (EV6), never SOC: only the first is the page's own renaming */
  const two = (name) => ({ name, cmd: "2201021", init: "", group: "default", type: "specific", parameters: [{ name, expression: "B7", unit: "" }] });
  const one = { name: "x", cmd: "2201019", init: "", group: "default", type: "specific", parameters: [{ name: "SOC", expression: "B1", unit: "%" }, { name: "HV_C_V_001", expression: "B2", unit: "V" }] };
  if (!listDir) {
    let dlg = share.open({ name: "Kia: EV6 2027", init: "", pids: [one, two("HV_C_V_001_2")], cars: async () => CARS }); await sleep(60);
    check("I2 the name is put back and that is said", p.status() === "Ready" && /The list has a name twice here: HV_C_V_001_2 goes out as HV_C_V_001\./.test(p.dlg().textContent), p.status());
    dlg.close(); await sleep(10);
    dlg = share.open({ name: "Kia: EV6 2027", init: "", pids: [one, two("SOC_2")], cars: async () => CARS }); await sleep(60);
    check("I3 a name the user numbered is asked for", p.status() === "1 thing to settle" && !!p.item("SOC_2"), p.status());
    dlg.close(); }
  p.end();
}
check("no page error in the whole run", allErrs.length === 0, allErrs.slice(0, 4));
console.log((fails ? "PROFILE SHARE PROBE FAIL" : "PROFILE SHARE PROBE PASS") + " (" + (total - fails) + " of " + total + " checks" + (listDir ? ", the real list" : "") + ")");
process.exit(fails ? 1 : 0);
