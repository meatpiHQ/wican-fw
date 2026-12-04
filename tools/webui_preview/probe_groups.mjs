/* Probe (2026-12-03, GitHub issue #1048): the Groups tab of Automate >
   Parameters, the group picker of a row, and the hand-over to the rule
   builder. A group's rate and its state at start were in the raw JSON
   alone, and a row's group was a text field (a name that matched no group
   had the device refuse the whole tables). When a group polls is set by
   automations (event_manager while rules: the one place for triggers); the
   tab shows them and starts one. Runs over the mock API.
     A  every group with its rate, its state at start and its automation in
        words
     B  the live state: switched off, polling, polling with a hold running
     C  the rate and "on at start" edited: Apply sends period_ms and
        enabled_default
     D  "Poll only while..." on a group that is on at start: asked, the group
        switched off at start and applied, the rule builder opens with the
        rule filled in (the trigger, a live condition, undo, a hold of 60 s,
        values older than 120 s ignored)
     E  the rule is added: its sentence says the hold
     F  Add group (a name, a duplicate refused); a group with rows cannot be
        removed, an empty one can
     G  a row's Group is a list of the groups, "New group..." makes one and
        Apply sends the row in it
     H  the rule builder's template "Poll a group only while the car is on"
     I  no page error in the whole run
   usage: node probe_groups.mjs   (after make_preview.py; node >= 20) */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0, total = 0;
const check = (n, ok, extra) => { total++; console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra).slice(0, 400) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };

/* the 2012 Volt's shape: single-wire filters in "sw" (always on), HS PIDs
   in "drive" (off at start, a while rule on the power mode) and "charging" */
const table = () => JSON.parse(JSON.stringify({
  version: 1,
  groups: [
    { name: "default", enabled_default: true, period_ms: 1000 },
    { name: "sw", enabled_default: true, period_ms: 5000 },
    { name: "drive", enabled_default: false, period_ms: 2000 },
    { name: "charging", enabled_default: true, period_ms: 10000 },
  ],
  pids: [
    { name: "SOC", cmd: "015B1", group: "drive", period_ms: 0, type: "custom", parameters: [{ name: "SOC", expression: "B3/2.55", unit: "%" }] },
    { name: "CHG_AC_V", cmd: "2243691", group: "charging", period_ms: 0, type: "custom", parameters: [{ name: "CHG_AC_V", expression: "B4", unit: "V" }] },
  ],
  filters: [
    { name: "PowerMode", frame_id: 0x10718040, monitor_ms: 1500, period_ms: 1000, group: "sw", bus: "sw",
      parameters: [{ name: "SW_PWRMODE", expression: "B0&3", unit: "" }, { name: "SW_CHGRSTAT", expression: "B1", unit: "" }] },
  ],
}));
const rules = [
  { name: "drive_on", on: "autopid.param", match: { param: "SW_PWRMODE" },
    when: [{ value: "${autopid.SW_PWRMODE}", op: ">=", val: 1 }],
    do: "autopid.group", with: { group: "drive", enabled: true }, undo: true, hold_s: 60, fresh_s: 120 },
];
const live = [
  { name: "default", enabled: true, period_ms: 1000 },
  { name: "sw", enabled: true, period_ms: 5000 },
  { name: "drive", enabled: false, period_ms: 2000 },
  { name: "charging", enabled: true, period_ms: 10000 },
];

function boot(preset, url) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: url || "http://wican.local/#/automate/parameters", pretendToBeVisual: true, virtualConsole: vc,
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
  const tab = async (name) => { const b = $$(".seg button").find((x) => x.textContent === name); if (!b) return false; b.click(); await sleep(600); return true; };
  const modalBtn = (re) => $$("#modal-root .acts button").find((x) => re.test(x.textContent));
  const apply = async () => {
    const before = puts.length;
    const all = $$("button.btn.pri").filter((b) => b.textContent === "Apply Configuration" && b.isConnected);
    if (!all.length) return false;
    all[all.length - 1].click(); await sleep(600);
    const later = modalBtn(/later|Not now|Cancel/i); if (later) later.click();
    await sleep(200);
    return puts.length === before + 1;
  };
  const sent = () => puts[puts.length - 1] || {};
  const box = (name) => $$("div").find((x) => { const b = x.firstChild && x.firstChild.firstChild; return b && b.tagName === "B" && b.textContent === name && x.firstChild.classList && x.firstChild.classList.contains("rowflex"); });
  const btn = (root, re) => $$("button", root).find((b) => re.test(b.textContent.trim()) || re.test(b.title || ""));
  const edit = async (name) => { const g = box(name); const b = g && btn(g, /Edit/); if (b) { b.click(); await sleep(200); } return box(name); };
  const modalAnswer = async (text) => { const inp = $("#modal-root input"); if (!inp) return false; inp.value = text; modalBtn(/^OK$/).click(); await sleep(300); return true; };
  return { w, d, $, $$, set, errs, puts, tab, apply, sent, box, btn, edit, modalAnswer, modalBtn };
}

(async () => {
  const p = boot({ autopidCfg: table(), groupsLive: live, eventManager: { rules }, rulesRuntime: { drive_on: { active: false } } });
  await sleep(1800);
  check("the Groups tab is there", await p.tab("Groups"));
  await sleep(400);

  /* A */
  const txt = (n) => (p.box(n) || { textContent: "" }).textContent;
  check("A: every group is listed", ["default", "sw", "drive", "charging"].every((n) => !!p.box(n)));
  check("A: sw: its rate, on at start, no automation", /Every 5000 ms/.test(txt("sw")) && /on at start/.test(txt("sw")) && /no automation/.test(txt("sw")), txt("sw"));
  check("A: drive: off at start, its rule in words with the hold", /off at start/.test(txt("drive")) && /switches it on while SW_PWRMODE is at least 1, and 60 s after/.test(txt("drive")), txt("drive"));

  /* B */
  check("B: drive is switched off now, charging polls", /Switched off/.test(txt("drive")) && /Polling/.test(txt("charging")), [txt("drive"), txt("charging")]);

  /* C */
  let g = await p.edit("sw");
  const nums = p.$$("input[type=number]", g);
  p.set(nums[0], "2500"); await sleep(200); g = p.box("sw");
  const cb = p.$$("input[type=checkbox]", g)[0];
  cb.checked = false; cb.dispatchEvent(new p.w.Event("change", { bubbles: true })); await sleep(200);
  check("C: Apply sends the table", await p.apply());
  const sg = (p.sent().groups || []).find((x) => x.name === "sw") || {};
  check("C: sw goes every 2500 ms, off at start", sg.period_ms === 2500 && sg.enabled_default === false && !("enabled" in sg), sg);
  check("C: no group carries a when", !(p.sent().groups || []).some((x) => "when" in x));

  /* D */
  await p.tab("Groups"); g = await p.edit("charging");
  check("D: charging lists no automation yet", /No rules: the group follows its own on\/off switch/.test(g.textContent));
  const before = p.puts.length;
  p.btn(g, /Poll only while/).click(); await sleep(300);
  check("D: asked first (on at start)", /starts switched off/.test((p.$("#modal-root") || {}).textContent || ""));
  p.modalBtn(/Continue/).click(); await sleep(900);
  const later = p.modalBtn(/later|Not now/i); if (later) { later.click(); await sleep(300); }
  const cg = ((p.puts[p.puts.length - 1] || {}).groups || []).find((x) => x.name === "charging") || {};
  check("D: charging switched off at start and applied", p.puts.length === before + 1 && cg.enabled_default === false, cg);
  await sleep(1500);
  const mt = (p.$("#modal-root") || {}).textContent || "";
  check("D: the Rules page opens with the rule builder", /#\/events/.test(p.w.location.hash) && /Add rule/.test(mt), p.w.location.hash);
  const nameIn = p.$("#modal-root input[placeholder=short_name]");
  check("D: the rule is named after the group", !!nameIn && nameIn.value === "charging_on", nameIn && nameIn.value);
  check("D: its sentence: enable charging while SW_PWRMODE, 60 s after, values older than 120 s ignored",
    /charging/.test(mt) && /SW_PWRMODE/.test(mt) && /60 s after/.test(mt) && /older than 120 s/.test(mt), mt.slice(0, 500));
  const secs = p.$$("#modal-root input[type=number]").map((i) => i.value);
  check("D: the hold and the age fields carry 60 and 120", secs.includes("60") && secs.includes("120"), secs);

  /* E */
  p.modalBtn(/^Add rule$/).click(); await sleep(500);
  const rowsTxt = p.$$(".rl-row").map((r) => r.textContent).join(" | ");
  check("E: the rule is in the list, its sentence with the hold", /charging_on/.test(rowsTxt) && /60 s after/.test(rowsTxt), rowsTxt.slice(0, 400));

  /* F */
  const q = boot({ autopidCfg: table(), groupsLive: live, eventManager: { rules } });
  await sleep(1800); await q.tab("Groups"); await sleep(300);
  q.btn(q.$("body"), /^Add group$/).click(); await sleep(300);
  check("F: Add group asks for a name", await q.modalAnswer("night"));
  check("F: the new group is listed, on at start", !!q.box("night") && /on at start/.test(q.box("night").textContent));
  q.btn(q.$("body"), /^Add group$/).click(); await sleep(300);
  await q.modalAnswer("night");
  check("F: a second 'night' is refused", q.$$("b").filter((b) => b.textContent === "night").length === 1);
  const delSw = q.$$("button", q.box("sw")).find((b) => /Move its rows/.test(b.title || ""));
  check("F: a group with rows cannot be removed", !!delSw && delSw.disabled);
  q.$$("button", q.box("night")).find((b) => b.title === "Remove this group").click(); await sleep(200);
  check("F: an empty group can", !q.box("night"));

  /* G */
  await q.tab("Custom PIDs"); await sleep(300);
  const row = q.$$(".pidrow").find((r) => [...r.querySelectorAll("input")].some((i) => i.value === "SOC"));
  const caret = row && q.$(".caret", row); if (caret) { caret.click(); await sleep(300); }
  const gsel = q.$$("select").find((s) => [...s.options].some((o) => /New group/.test(o.textContent)));
  check("G: a row's Group lists the groups and New group", !!gsel && ["default", "sw", "drive", "charging"].every((n) => [...gsel.options].some((o) => o.value === n)), gsel && [...gsel.options].map((o) => o.value));
  if (gsel) { q.set(gsel, "__new"); await sleep(300); await q.modalAnswer("hourly"); await sleep(200); }
  check("G: Apply sends it", await q.apply());
  const soc = (q.sent().pids || []).find((x) => x.name === "SOC") || {};
  check("G: SOC goes in the new group, and the group with it", soc.group === "hourly" && (q.sent().groups || []).some((x) => x.name === "hourly"), { soc: soc.group, groups: (q.sent().groups || []).map((x) => x.name) });

  /* H */
  const r = boot({ autopidCfg: table(), groupsLive: live }, "http://wican.local/#/events");
  await sleep(1800);
  const tplBtn = r.$$("button").find((b) => /Templates/.test(b.textContent));
  tplBtn.click(); await sleep(200);
  const item = r.$$(".menu button").find((b) => /Poll a group only while the car is on/.test(b.textContent));
  check("H: the template is offered", !!item);
  if (item) { item.click(); await sleep(400); }
  const ht = (r.$("#modal-root") || {}).textContent || "";
  check("H: it fills a while rule with a 60 s hold and a 120 s age", /60 s after/.test(ht) && /older than 120 s/.test(ht), ht.slice(0, 400));

  /* I */
  const errs = [...p.errs, ...q.errs, ...r.errs];
  check("I: no page error", errs.length === 0, errs.slice(0, 3));
  console.log((fails ? "FAILED " : "ALL PASS ") + (total - fails) + "/" + total);
  process.exit(fails ? 1 : 0);
})();
