/* Probe (2026-12-11): Class, Min and Max of a parameter on Automate > Parameters,
   over the mock.

   Ali, on a CAN filter of his own: "looks like we don't have class, unit and others
   like PIDs parameters?". No list of the page had a field for a parameter's class,
   min or max: a profile, the scan or a DBC file brought them, a row typed in by hand
   could not get them. From the mock-up he chose the second line on demand: every
   parameter row of the PID lists and of the CAN filters lists ends in a small arrow
   that opens a line with Class, Min and Max.

   The firmware reads the three for every row (autopid_config.c, parse_params). What
   the page must hold to: a field nobody touched goes back as stored (a profile
   writes its limits as strings), an edited limit goes as a number, an edited class
   in lower case, an emptied field drops its key.

   The probe's table: a standard PID with the SAE table's class and range, a J1939
   group, a custom PID with nothing, a vehicle-specific PID as a profile stores it
   (limits as strings, a class "none", a type), the vehicle's filter with a class and
   a custom filter with nothing.

   On Custom PIDs:
     A  a parameter row ends in an arrow, not marked; nothing of the line is in the
        page before it is opened; opened it has Class, Min and Max with their labels
        and placeholders, and an info bubble that says what they do
     B  an edit: the class in lower case, the limits as numbers; Unsaved edits; the
        arrow marked and its tooltip naming the three; Min above Max marks both
     C  the line stays open and filled when the list is built again; the arrow
        closes it
     D  the same line on a parameter of a custom CAN filter
     E  Apply: the edited rows carry the three, every other row goes byte for byte
   On Vehicle Specific:
     F  a profile's row shows what is stored; the arrow is marked for a limit and
        not for the class "none" alone; an emptied field drops its key, an untouched
        one stays the stored string, the type is kept
     G  the vehicle's CAN filter shows its class
   On Standard PIDs:
     H  the SAE table's class and range shown; the bubble says a value outside is
        set to the limit; a J1939 group's bubble says it is dropped
   Everywhere:
     I  lines opened and closed with no edit leave nothing unsaved
     J  one list of classes on the page, the field points at it
     K  no page error in the whole run
   usage: node probe_param_class.mjs   (after make_preview.py; node >= 20) */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0, total = 0;
const check = (n, ok, extra) => { total++; console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra).slice(0, 500) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };

const STD = { name: "EngineCoolantTemp", cmd: "01051", group: "default", period_ms: 1000, type: "std",
  parameters: [{ name: "EngineCoolantTemp", expression: "B3-40", unit: "degC", class: "temperature", min: -40, max: 215 }] };
const PGN = { name: "EngineSpeed", cmd: "PGN:F004", group: "default", period_ms: 0, type: "std",
  parameters: [{ name: "EngineSpeed", expression: "(B3+B4*256)*0.125", unit: "rpm", class: "frequency", min: 0, max: 8031.875 }] };
const CUS = { name: "OilTemp", cmd: "2101AF1", group: "default", period_ms: 2000, type: "custom",
  parameters: [{ name: "OilTemp", expression: "B4-40", unit: "°C" }] };
const VEH = { name: "2201057", cmd: "2201057", init: "ATSH7E4;ATFCSH7E4;", group: "default", period_ms: 0, type: "specific", parameters: [
  { name: "SOH", expression: "[B34:B35]/10", unit: "%", class: "none", min: "0", max: "105" },
  { name: "SOC_D", expression: "B33/2", unit: "%", class: "battery" },
  { name: "CHARGING", expression: "(B15&32)/32", unit: "", class: "battery_charging", type: "binary_sensor" }] };
const FVEH = { frame_id: 644, monitor_ms: 500, period_ms: 0, group: "default", profile: true,
  parameters: [{ name: "SPEED", expression: "[B4:B5]/98", unit: "km/h", class: "speed" }] };
const FCUS = { name: "SOC_Charging_filter", frame_id: 0x563, monitor_ms: 2000, period_ms: 5000, group: "default",
  parameters: [{ name: "SOC_Charging_filter", expression: "[B4:B5]/72", unit: "%" }] };
const table = () => JSON.parse(JSON.stringify({
  version: 1,
  groups: [{ name: "default", enabled_default: true, period_ms: 1000 }],
  pids: [STD, PGN, CUS, VEH],
  filters: [FVEH, FCUS],
}));

function boot(preset) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/#/automate", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = preset || {};
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
      w.Element.prototype.scrollIntoView = () => {};
    },
  });
  const w = dom.window, d = () => w.document;
  w.addEventListener("error", (e) => errs.push("window.onerror: " + e.message));
  w.addEventListener("unhandledrejection", (e) => errs.push("unhandledrejection: " + (e.reason && e.reason.message || e.reason)));
  const $ = (sel, root) => (root || d()).querySelector(sel), $$ = (sel, root) => [...(root || d()).querySelectorAll(sel)];
  const fire = (el, type) => el.dispatchEvent(new w.Event(type, { bubbles: true }));
  const set = (el, v, type) => { el.value = v; fire(el, type || "change"); };
  const puts = [];
  const origFetch = w.fetch;
  w.fetch = (u, o) => {
    if (o && o.method === "PUT" && /\/api\/autopid\/config/.test(String(u))) puts.push(JSON.parse(o.body));
    return origFetch(u, o);
  };
  const tab = async (name) => { const b = $$(".seg button").find((x) => x.textContent === name); if (!b) return false; b.click(); await sleep(400); return true; };
  const apply = async () => {
    const before = puts.length;
    const all = $$("button.btn.pri").filter((b) => b.textContent === "Apply Configuration");
    if (!all.length) return false;
    all[all.length - 1].click(); await sleep(500);
    return puts.length === before + 1;
  };
  /* a row of the tab's PID list (list "pid") or CAN filters list (list "flt"), by
     the name it shows; open() presses its caret when it is closed */
  const rows = (list) => $$(list === "flt" ? ".fltl .pidrow" : ".pidl:not(.fltl) .pidrow");
  /* a standard row's name is text (its first input is the RX ID), the others' a field */
  const rowName = (r) => { const s = $(".main > .nm", r), i = $(".main > input", r); return s ? s.textContent : i ? i.value : ""; };
  const row = (list, re) => rows(list).find((r) => re.test(rowName(r)));
  const open = async (list, re) => { let r = row(list, re); if (r && !r.classList.contains("open")) { $(".caret", r).click(); await sleep(150); r = row(list, re); } return r; };
  /* the parameter rows of an opened row: each with its arrow and the line behind it */
  const prms = (r) => $$(".det .prm:not(.prm-head)", r).map((el) => ({ el, name: ($$("input", el)[1] || {}).value, arrow: $(".more", el), line: el.nextElementSibling }));
  const prm = (r, name) => prms(r).find((x) => x.name === name);
  const shown = (x) => !!x.line && x.line.classList.contains("prm-more") && x.line.style.display !== "none";
  const fields = (x) => ({ cls: $(".pcls", x.line), min: $(".pmin", x.line), max: $(".pmax", x.line) });
  const vals = (x) => { const f = fields(x); return [f.cls && f.cls.value, f.min && f.min.value, f.max && f.max.value]; };
  const dirty = () => $$(".chip.warn").some((c) => /Unsaved edits/.test(c.textContent) && c.style.display !== "none");
  return { w, d, $, $$, fire, set, errs, puts, tab, apply, rows, row, open, prms, prm, shown, fields, vals, dirty,
    lastPut: () => puts[puts.length - 1], close: () => dom.window.close() };
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const pidOf = (put, name) => (put.pids || []).find((x) => x.name === name);
const fltOf = (put, id) => (put.filters || []).find((x) => x.frame_id === id);
const allErrs = [];

/* ================= Custom PIDs ================= */
{
  const p = boot({ autopidCfg: table() });
  const { $, $$ } = p;
  await sleep(2500);
  check("the Parameters tab offers Custom PIDs", await p.tab("Custom PIDs"));

  /* ---- A ---- */
  let r = await p.open("pid", /^OilTemp$/);
  let x = r && p.prm(r, "OilTemp");
  check("A: the parameter row ends in an arrow, closed and not marked",
    !!x && !!x.arrow && x.arrow.textContent === "▸" && x.arrow.getAttribute("aria-expanded") === "false" && !x.arrow.classList.contains("set"),
    x && x.arrow && [x.arrow.textContent, x.arrow.className]);
  check("A: its tooltip says what it opens", !!x && x.arrow.title === "Show Class, Min and Max of this parameter", x && x.arrow.title);
  check("A: the row keeps its fields: name, expression, unit, live value", !!x && $$("input", x.el).length === 4 && !!$(".lv", x.el), x && $$("input", x.el).length);
  check("A: nothing of the line is in the page before it is opened", !!x && !!x.line && !p.shown(x) && x.line.children.length === 0 && !$$(".prm-more input", r).length);
  check("A: the head row has a place for the arrow", $$(".det .prm-head > span", r).length === 7, $$(".det .prm-head > span", r).length);
  x.arrow.click(); await sleep(50);
  check("A: the arrow opens the line", p.shown(x) && x.arrow.textContent === "▾" && x.arrow.getAttribute("aria-expanded") === "true" && /^Hide Class, Min and Max/.test(x.arrow.title), [x.arrow.textContent, x.arrow.title]);
  {
    const f = p.fields(x), labels = $$("label", x.line).map((l) => l.textContent);
    check("A: Class, Min and Max, each with its label", same(labels, ["Class", "Min", "Max"]) && !!f.cls && !!f.min && !!f.max &&
      $$("label", x.line).every((l) => !!p.d().getElementById(l.getAttribute("for"))), labels);
    check("A: empty, with placeholders that say what empty means", same(p.vals(x), ["", "", ""]) && f.cls.placeholder === "none" && f.min.placeholder === "no limit" && f.max.placeholder === "no limit",
      [p.vals(x), f.cls.placeholder, f.min.placeholder]);
    check("A: the limits are number fields that take a fraction", f.min.type === "number" && f.max.type === "number" && f.min.getAttribute("step") === "any");
    const ib = $(".ibtn", x.line);
    check("A: an info button at the end of the line", !!ib && ib.getAttribute("aria-label") === "About Class, Min and Max");
    if (ib) ib.click(); await sleep(100);
    const bub = ($(".ibubble") || {}).textContent || "";
    check("A: the bubble says what the three do, and that a value outside is dropped",
      /^Class, Min and Max/.test(bub) && /Home Assistant/.test(bub) && /dashboard tile/.test(bub) && /outside them is dropped/.test(bub) && /empty for no limit/.test(bub), bub.slice(0, 160));
    if (ib) ib.click(); await sleep(50);
    check("A: the button again closes it", !$(".ibubble"));
  }

  /* ---- J ---- */
  {
    const lists = $$("datalist#prm-classes"), f = p.fields(x);
    const opts = lists[0] ? $$("option", lists[0]).map((o) => o.value) : [];
    check("J: one list of classes on the page, the Class field points at it", lists.length === 1 && f.cls.getAttribute("list") === "prm-classes", lists.length);
    check("J: it offers the classes a car's values have", ["battery", "temperature", "voltage", "current", "power", "speed", "distance", "pressure"].every((c) => opts.includes(c)), opts);
  }

  /* ---- B ---- */
  check("B: nothing unsaved before", !p.dirty());
  {
    const f = p.fields(x);
    p.set(f.cls, " Temperature "); await sleep(30);
    check("B: a class is kept in lower case, without the blanks", f.cls.value === "temperature", f.cls.value);
    check("B: Unsaved edits", p.dirty());
    p.set(f.min, "200"); p.set(f.max, "150.5"); await sleep(30);
    check("B: Min above Max marks both fields and says why", f.min.classList.contains("bad") && f.max.classList.contains("bad") && /Min is above Max/.test(f.min.title), [f.min.className, f.min.title]);
    p.set(f.min, "-40"); await sleep(30);
    check("B: put right, the marks go", !f.min.classList.contains("bad") && !f.max.classList.contains("bad") && /lowest value/.test(f.min.title), [f.min.className, f.min.title]);
    check("B: the arrow is marked, its tooltip names the three", x.arrow.classList.contains("set") && x.arrow.title === "Hide Class, Min and Max of this parameter: Class temperature, Min -40, Max 150.5", x.arrow.title);
  }

  /* ---- C ---- */
  $(".caret", r).click(); await sleep(150);                       /* the PID closed ... */
  r = await p.open("pid", /^OilTemp$/);                           /* ... and opened: the list was built again twice */
  x = r && p.prm(r, "OilTemp");
  check("C: the line is still open and filled after the list was built again", !!x && p.shown(x) && same(p.vals(x), ["temperature", "-40", "150.5"]) && x.arrow.classList.contains("set"), x && p.vals(x));
  x.arrow.click(); await sleep(50);
  check("C: the arrow closes the line, and stays marked", !p.shown(x) && x.arrow.textContent === "▸" && x.arrow.classList.contains("set") &&
    x.arrow.title === "Show Class, Min and Max of this parameter: Class temperature, Min -40, Max 150.5", x.arrow.title);

  /* ---- D: a custom CAN filter's parameter ---- */
  let fr = await p.open("flt", /^SOC_Charging_filter$/);
  let fx = fr && p.prm(fr, "SOC_Charging_filter");
  check("D: a CAN filter's parameter row has the arrow too, not marked", !!fx && !!fx.arrow && !fx.arrow.classList.contains("set") && !p.shown(fx));
  fx.arrow.click(); await sleep(50);
  {
    const f = p.fields(fx);
    check("D: its line has the three fields, empty", p.shown(fx) && same(p.vals(fx), ["", "", ""]));
    p.set(f.cls, "battery"); p.set(f.min, "0"); p.set(f.max, "100"); await sleep(30);
    check("D: filled in: the arrow marked", fx.arrow.classList.contains("set") && /Class battery, Min 0, Max 100$/.test(fx.arrow.title), fx.arrow.title);
    const bub0 = $(".ibtn", fx.line); if (bub0) bub0.click(); await sleep(100);
    check("D: its bubble is the same one", /outside them is dropped/.test(($(".ibubble") || {}).textContent || ""));
    if (bub0) bub0.click(); await sleep(50);
  }

  /* ---- E ---- */
  check("E: Apply sends the table", await p.apply());
  {
    const put = p.lastPut() || {};
    const cp = (pidOf(put, "OilTemp") || {}).parameters || [], fp = (fltOf(put, 0x563) || {}).parameters || [];
    check("E: the custom PID's parameter carries the class and the limits as numbers",
      same(cp, [{ name: "OilTemp", expression: "B4-40", unit: "°C", class: "temperature", min: -40, max: 150.5 }]), cp);
    check("E: the custom filter's parameter carries them too",
      same(fp, [{ name: "SOC_Charging_filter", expression: "[B4:B5]/72", unit: "%", class: "battery", min: 0, max: 100 }]), fp);
    check("E: the standard PID, the J1939 group and the vehicle's PID go byte for byte (limits as strings, the type)",
      same(pidOf(put, "EngineCoolantTemp"), STD) && same(pidOf(put, "EngineSpeed"), PGN) && same(pidOf(put, "2201057"), VEH), pidOf(put, "2201057"));
    check("E: the vehicle's filter goes byte for byte", same(fltOf(put, 644), FVEH), fltOf(put, 644));
  }
  allErrs.push(...p.errs); p.close();
}

/* ================= Vehicle Specific ================= */
{
  const p = boot({ autopidCfg: table() });
  const { $ } = p;
  await sleep(2500);
  check("the Parameters tab offers Vehicle Specific", await p.tab("Vehicle Specific"));

  /* ---- F ---- */
  let r = await p.open("pid", /^2201057$/);
  let soh = r && p.prm(r, "SOH"), socd = r && p.prm(r, "SOC_D"), chg = r && p.prm(r, "CHARGING");
  check("F: three parameters, each with an arrow", !!soh && !!socd && !!chg && p.prms(r).every((x) => !!x.arrow));
  check("F: marked for a limit (SOH) and for a class (SOC_D, CHARGING)", !!soh && soh.arrow.classList.contains("set") && socd.arrow.classList.contains("set") && chg.arrow.classList.contains("set"));
  check("F: the tooltip leaves the class \"none\" out", !!soh && soh.arrow.title === "Show Class, Min and Max of this parameter: Min 0, Max 105", soh && soh.arrow.title);
  soh.arrow.click(); socd.arrow.click(); await sleep(50);
  check("F: the line shows what the profile stored", same(p.vals(soh), ["none", "0", "105"]) && same(p.vals(socd), ["battery", "", ""]), [p.vals(soh), p.vals(socd)]);

  /* ---- I ---- */
  check("I: opening lines leaves nothing unsaved", !p.dirty());
  socd.arrow.click(); await sleep(50);
  check("I: nor does closing one", !p.shown(socd) && !p.dirty());

  {
    const f = p.fields(soh);
    p.set(f.max, ""); p.set(f.cls, ""); await sleep(30);
    check("F: with the class and Max emptied the arrow stays marked for Min alone", soh.arrow.classList.contains("set") && /: Min 0$/.test(soh.arrow.title), soh.arrow.title);
    check("F: Unsaved edits", p.dirty());
  }

  /* ---- G ---- */
  let fr = await p.open("flt", /^SPEED$/);
  let sp = fr && p.prm(fr, "SPEED");
  check("G: the vehicle's CAN filter: the arrow marked for its class", !!sp && sp.arrow.classList.contains("set") && /: Class speed$/.test(sp.arrow.title), sp && sp.arrow.title);
  sp.arrow.click(); await sleep(50);
  check("G: its line shows the class", same(p.vals(sp), ["speed", "", ""]), p.vals(sp));
  {
    const f = p.fields(sp);
    p.set(f.min, "0"); p.set(f.max, "300"); await sleep(30);
  }

  check("F: Apply sends the table", await p.apply());
  {
    const put = p.lastPut() || {};
    const vp = (pidOf(put, "2201057") || {}).parameters || [];
    check("F: an emptied field drops its key, the untouched Min stays the stored string",
      same(vp[0], { name: "SOH", expression: "[B34:B35]/10", unit: "%", min: "0" }), vp[0]);
    check("F: the other two parameters go as stored, the type with them", same(vp[1], VEH.parameters[1]) && same(vp[2], VEH.parameters[2]), vp.slice(1));
    const sf = fltOf(put, 644) || {};
    check("G: the vehicle's filter keeps its tag and its class and gets the limits",
      sf.profile === true && same(sf.parameters, [{ name: "SPEED", expression: "[B4:B5]/98", unit: "km/h", class: "speed", min: 0, max: 300 }]), sf);
    check("F: the custom rows and the standard rows go byte for byte",
      same(pidOf(put, "OilTemp"), CUS) && same(pidOf(put, "EngineCoolantTemp"), STD) && same(fltOf(put, 0x563), FCUS));
  }
  allErrs.push(...p.errs); p.close();
}

/* ================= Standard PIDs ================= */
{
  const p = boot({ autopidCfg: table() });
  const { $ } = p;
  await sleep(2500);
  check("the Parameters tab offers Standard PIDs", await p.tab("Standard PIDs"));

  /* ---- H ---- */
  let r = await p.open("pid", /^EngineCoolantTemp$/);
  let x = r && p.prm(r, "EngineCoolantTemp");
  check("H: a standard PID's parameter: the arrow marked with the SAE table's class and range",
    !!x && x.arrow.classList.contains("set") && x.arrow.title === "Show Class, Min and Max of this parameter: Class temperature, Min -40, Max 215", x && x.arrow.title);
  x.arrow.click(); await sleep(50);
  check("H: the line shows them", same(p.vals(x), ["temperature", "-40", "215"]), p.vals(x));
  {
    const ib = $(".ibtn", x.line); if (ib) ib.click(); await sleep(100);
    const bub = ($(".ibubble") || {}).textContent || "";
    check("H: the bubble says a standard PID's value outside is set to the limit, and where the three come from",
      /For a standard PID a decoded value outside them is set to the limit/.test(bub) && /SAE table/.test(bub) && !/is dropped/.test(bub), bub.slice(0, 200));
    if (ib) ib.click(); await sleep(50);
  }
  r = await p.open("pid", /^EngineSpeed$/);
  let g = r && p.prm(r, "EngineSpeed");
  check("H: a J1939 group's parameter has the arrow, marked", !!g && g.arrow.classList.contains("set"));
  g.arrow.click(); await sleep(50);
  {
    const ib = $(".ibtn", g.line); if (ib) ib.click(); await sleep(100);
    const bub = ($(".ibubble") || {}).textContent || "";
    check("H: its bubble says a value outside is dropped", /outside them is dropped/.test(bub) && !/set to the limit/.test(bub), bub.slice(0, 200));
    if (ib) ib.click(); await sleep(50);
    check("H: its line shows the group's range", same(p.vals(g), ["frequency", "0", "8031.875"]), p.vals(g));
  }

  /* ---- I ---- */
  check("I: nothing unsaved after looking", !p.dirty());
  {
    const f = p.fields(p.prm(await p.open("pid", /^EngineCoolantTemp$/), "EngineCoolantTemp"));
    p.set(f.max, "130"); await sleep(30);
  }
  check("H: Apply sends the table", await p.apply());
  {
    const put = p.lastPut() || {};
    check("H: the edited Max goes as a number, the rest of the standard row as stored",
      same(pidOf(put, "EngineCoolantTemp"), { ...STD, parameters: [{ ...STD.parameters[0], max: 130 }] }), pidOf(put, "EngineCoolantTemp"));
    check("H: every other row byte for byte", same(pidOf(put, "EngineSpeed"), PGN) && same(pidOf(put, "OilTemp"), CUS) && same(pidOf(put, "2201057"), VEH) && same(put.filters, [FVEH, FCUS]));
  }
  allErrs.push(...p.errs); p.close();
}

/* ---- K ---- */
check("K: no page error in the whole run", allErrs.length === 0, allErrs.slice(0, 3));

console.log(fails ? "PARAM CLASS PROBE FAIL (" + fails + " of " + total + ")" : "PARAM CLASS PROBE PASS (" + total + " checks)");
