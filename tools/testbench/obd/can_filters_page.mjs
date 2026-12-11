/* The page leg of the CAN filters bench (2026-11-14): the unit's own embedded page,
   in Chrome, against the unit. Run by can_filters_bench.py while its generator puts
   the frames on the bus and its table is in place (one standard PID, the vehicle's
   filter "Road speed" on 0x284, the custom filters on 0x3B3, 0x4D0, 0x6F1 and the
   29-bit 0x18FEE000; the speed frame reads 60 km/h, the 0x3B3 frame 7, the 29-bit
   one 34).

     p1  Automate > Parameters > Custom PIDs: the CAN filters list shows the four
         custom filters with their IDs in hex, the live values beside 0x3B3 and
         the 29-bit ID
     p2  Add CAN filter: a row, opened; the ID typed as a plain 644 reads 0x284
         (decimal, as on the 4.x page) and as 0x284 the same; a listen time, an
         expression and a unit typed in
     p3  Test on that row: the dialog shows the whole frame and 60 km/h
     p4  Apply Configuration: the unit's table carries the filter as typed, with
         no tag (a custom one), the unit reads it (60), the row shows it live
     p5  Vehicle Specific: the vehicle's filter under its name, live; a filter
         added there and applied is tagged profile:true on the unit and read (7)
     p6  Apply with a CAN filter that has no ID (2026-11-23, a user's report:
         "Rejected: filter 0: frame_id required" under Standard PIDs): Add CAN
         filter on Custom PIDs, then Apply on Standard PIDs sends nothing to the
         unit; Custom PIDs opens with the cursor in the filter's ID field, the
         line under the list names it; the row is removed again
     p7  no page error (checked last, after p8 and p9)
     p8  Class, Min and Max of a parameter (2026-12-11; no list of the page had a
         field for them): the parameter row of the filter added in p2 ends in an
         arrow that opens a line with the three; Class "Speed", Min 0 and Max 250
         typed in and applied are on the unit as speed, 0 and 250 (numbers) and the
         unit goes on reading 60; with Max 50 the unit takes no reading of it in
         12 s while the vehicle's filter on the same frame reads 60; with Max
         emptied the key is gone from the unit's table and the value is back
     p9  the same line on the standard PID: with Min 100000 the unit sets the
         value to the limit (a standard PID is not dropped); with Min emptied the
         key is gone and the first value the unit shows is the car's own

   node tools/testbench/obd/can_filters_page.mjs --base http://localhost:18081 [--out DIR]
   Prints PASS / FAIL lines and `PAGE LEG PASS` or `PAGE LEG FAIL`; the tables are
   left as the page made them (the bench restores them). Needs the Playwright
   devDependency of tools/webui_preview (`npm install` there once) and Chrome. */
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const { chromium } = createRequire(join(here, "..", "..", "webui_preview", "package.json"))("playwright");

const arg = (k, d) => { const i = process.argv.indexOf(k); return i > 0 && process.argv[i + 1] ? process.argv[i + 1] : d; };
const base = arg("--base", "http://localhost:18081");
const out = arg("--out", "shots_can_filters");
mkdirSync(out, { recursive: true });

let failed = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra).slice(0, 320) + "]" : "")); if (!ok) failed++; return ok; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const getJ = async (p) => { try { const r = await fetch(base + p, { signal: AbortSignal.timeout(8000) }); return r.ok ? await r.json() : null; } catch (e) { return null; } };
const value = async (name) => { const a = await getJ("/api/autopid"); const p = ((a && a.params) || []).find((x) => x.name === name); return p ? p.value : undefined; };
const waitValue = async (name, want, secs) => { let v; for (let i = 0; i < secs; i++) { v = await value(name); if (v === want) return v; await sleep(1000); } return v; };

const b = await chromium.launch({ channel: "chrome" });
const page = await (await b.newContext({ viewport: { width: 1280, height: 1000 } })).newPage();
const pageErrors = [];
let puts = 0;      /* every table the page sent to the unit */
page.on("request", (rq) => { if (rq.method() === "PUT" && /\/api\/autopid\/config/.test(rq.url())) puts++; });
page.on("pageerror", (e) => pageErrors.push(String(e.message || e)));
page.on("console", (m) => { if (m.type() === "error" && !/ERR_CONNECTION|ERR_EMPTY|ERR_TIMED|ERR_NETWORK|Failed to load resource/.test(m.text())) pageErrors.push(m.text()); });
const shot = async (name) => { try { await page.screenshot({ path: `${out}/${name}.png`, fullPage: true }); } catch (e) { } };
const rows = () => page.evaluate(() => [...document.querySelectorAll(".fltl .pidrow")].map((r) => ({
  name: r.querySelector(".fname").value, id: r.querySelector(".fid").value, mon: r.querySelector(".fmon").value,
  val: r.querySelector(".val").textContent, open: r.classList.contains("open") })));
const count = () => page.evaluate(() => (document.querySelector(".fltl .pidl-tools .help") || {}).textContent || "");
const modalText = () => page.evaluate(() => (document.querySelector("#modal-root") || {}).textContent || "");
const tab = async (name) => { await page.locator(".seg button", { hasText: new RegExp("^" + name + "$") }).first().click(); await sleep(900); };
const type = async (loc, text) => { await loc.fill(text); await loc.dispatchEvent("change"); await sleep(150); };
const apply = async () => {
  await page.locator("button.btn.pri", { hasText: /^Apply Configuration$/ }).last().click();
  for (let i = 0; i < 30; i++) { if (await page.evaluate(() => [...document.querySelectorAll(".toast")].some((t) => /Configuration applied/.test(t.textContent)))) return true; await sleep(300); }
  return false;
};

try {
  /* ---- p1 ---- */
  await page.goto(base + "/#/automate/parameters"); await sleep(4000);
  await tab("Custom PIDs"); await sleep(3200);       /* one look at the live values */
  let r = await rows();
  check("p1: the unit's page has the CAN filters list on Custom PIDs, with the four custom filters",
    r.length === 4 && r.map((x) => x.id).join() === "0x3B3,0x4D0,0x6F1,0x18FEE000" && (await count()) === "4 CAN filters · 5 parameters", { rows: r, count: await count() });
  check("p1: the live values beside 0x3B3 and the 29-bit ID, no data beside the ID nobody sends", r.length === 4 && r[0].val === "7" && r[2].val === "no data" && r[3].val === "34", r.map((x) => x.val));
  await shot("p1_custom");

  /* ---- p2 ---- */
  await page.locator(".flt-add").click(); await sleep(400);
  r = await rows();
  check("p2: Add CAN filter adds a row, opened, with no ID yet, 1000 ms listen", r.length === 5 && r[4].name === "NewFilter" && r[4].id === "" && r[4].mon === "1000" && r[4].open, r[4]);
  const row = () => page.locator(".fltl .pidrow").last();
  const prm = (n) => row().locator(".det .prm:not(.prm-head) input:not([type=checkbox])").nth(n);
  await type(row().locator(".fid"), "644");
  check("p2: a plain 644 is decimal: the field reads 0x284", (await rows())[4].id === "0x284", (await rows())[4].id);
  await type(row().locator(".fid"), "0x284");
  await type(row().locator(".fmon"), "300");
  await type(prm(1), "[B4:B5]/98");
  await type(prm(2), "km/h");
  r = await rows();
  check("p2: the ID typed as 0x284 reads 0x284, the listen time 300", r[4].id === "0x284" && r[4].mon === "300", r[4]);

  /* ---- p3 ---- */
  await row().locator(".main button", { hasText: /^Test$/ }).click();
  let t = "";
  for (let i = 0; i < 20 && !/^Test: /.test(t); i++) { await sleep(300); t = await modalText(); }
  check("p3: Test shows the whole frame, its data and 60 km/h",
    /^Test: NewFilter/.test(t) && /the frame came after \d+ ms/.test(t) && /< 284 02 1E 02 1F 16 F8 4E 20/.test(t) &&
    /\(B0 is the first data byte\): 02 1E 02 1F 16 F8 4E 20/.test(t) && /DecodedNewFilter60km\/h/.test(t), t.slice(0, 400));
  await shot("p3_test");
  await page.locator("#modal-root .acts button", { hasText: /Close/ }).click(); await sleep(300);

  /* ---- p4 ---- */
  check("p4: Apply Configuration is taken by the unit", await apply());
  {
    const cfg = await getJ("/api/autopid/config");
    const f = ((cfg && cfg.filters) || []).find((x) => x.name === "NewFilter");
    check("p4: the unit's table carries the filter as typed, a custom one (no tag)",
      !!f && JSON.stringify(f) === JSON.stringify({ name: "NewFilter", frame_id: 644, monitor_ms: 300, period_ms: 5000, group: "default", parameters: [{ name: "NewFilter", expression: "[B4:B5]/98", unit: "km/h" }] }), f);
    check("p4: the unit reads it", (await waitValue("NewFilter", 60, 12)) === 60, await value("NewFilter"));
    await sleep(3000);
    r = await rows();
    check("p4: the row shows it live", r.length === 5 && r[4].val === "60 km/h", r.map((x) => x.val));
    await shot("p4_applied");
  }

  /* ---- p5 ---- */
  await tab("Vehicle Specific"); await sleep(3200);
  r = await rows();
  check("p5: Vehicle Specific lists the vehicle's filter alone, under its name, live",
    r.length === 1 && r[0].name === "Road speed" && r[0].id === "0x284" && r[0].val === "60 km/h", r);
  await page.locator(".flt-add").click(); await sleep(400);
  await type(row().locator(".fid"), "0x3B3");
  await type(prm(0), "PageDoor");
  check("p5: a filter added on this tab is applied", await apply());
  {
    const cfg = await getJ("/api/autopid/config");
    const f = ((cfg && cfg.filters) || []).find((x) => x.frame_id === 947 && x.profile === true);
    check("p5: on the unit it is one of the vehicle's (profile:true), the custom filter on 0x3B3 beside it untouched",
      !!f && f.parameters.length === 1 && f.parameters[0].name === "PageDoor" &&
      (cfg.filters || []).some((x) => x.frame_id === 947 && !x.profile && x.parameters[0].name === "FLT_DOOR"), f);
    check("p5: the unit reads it", (await waitValue("PageDoor", 7, 12)) === 7, await value("PageDoor"));
    await shot("p5_vehicle");
  }

  /* ---- p6: Apply with a CAN filter that has no ID (2026-11-23, a user's report) ---- */
  await tab("Custom PIDs");
  const stored = JSON.stringify(await getJ("/api/autopid/config"));
  await page.locator(".flt-add").click(); await sleep(400);
  const blank = (await rows()).pop();
  await tab("Standard PIDs");
  const putsBefore = puts;
  await page.locator("button.btn.pri", { hasText: /^Apply Configuration$/ }).last().click(); await sleep(1500);
  const st = await page.evaluate(() => {
    const line = document.querySelector(".fltl .flt-ask"), a = document.activeElement;
    return {
      tab: [...document.querySelectorAll(".seg button.on")].map((x) => x.textContent.trim()).find((t) => /^(Standard PIDs|Custom PIDs|Vehicle Specific|Raw Config)$/.test(t)) || "",
      line: line && line.style.display !== "none" ? line.textContent : "",
      rejected: [...document.querySelectorAll(".pidl-err:not(.flt-ask)")].filter((l) => l.style.display !== "none" && l.textContent).map((l) => l.textContent),
      toasts: [...document.querySelectorAll(".toast")].map((t) => t.textContent),
      cursor: a && a.classList.contains("fid") && a.closest(".pidrow") ? a.closest(".pidrow").querySelector(".fname").value : "",
    };
  });
  await shot("p6_no_id");
  check("p6: Add CAN filter left a row with no ID", !!blank && blank.id === "" && /^NewFilter/.test(blank.name), blank);
  check("p6: Apply on Standard PIDs sends nothing to the unit, its table is as it was", puts === putsBefore && JSON.stringify(await getJ("/api/autopid/config")) === stored, { puts: puts - putsBefore });
  check("p6: Custom PIDs opens with the cursor in that filter's ID field", st.tab === "Custom PIDs" && !!blank && st.cursor === blank.name, st);
  check("p6: the line under the list names the filter and says what to do, the toast names the tab, nothing reads Rejected",
    !!blank && st.line === "Not sent: the CAN filter " + blank.name + " has no CAN ID. Enter the ID of the frame it reads, or remove the filter, then Apply Configuration again." &&
    st.toasts.some((t) => t.includes("Not sent: the CAN filter " + blank.name + " on Custom PIDs has no CAN ID")) && st.rejected.length === 0, st);
  /* the row is taken out again: the table stays as the legs above made it */
  await row().locator(".main button.danger").click(); await sleep(400);
  check("p6: with the filter removed the line goes", (await page.evaluate(() => { const l = document.querySelector(".fltl .flt-ask"); return l && l.style.display !== "none" ? l.textContent : ""; })) === "" && (await rows()).length === 5,
    (await rows()).length);

  /* ---- p8, p9: Class, Min and Max of a parameter (2026-12-11) ---- */
  /* a row of the tab's PID list ("pid") or CAN filters list ("flt") by the name it
     shows (a standard row's name is text, the others' a field), opened where it is
     closed */
  const rowOf = async (list, name) => {
    const sel = list === "flt" ? ".fltl .pidrow" : ".pidl:not(.fltl) .pidrow";
    const i = await page.evaluate(([s, n]) => [...document.querySelectorAll(s)].findIndex((el) => {
      const f = el.querySelector(".fname"), t = el.querySelector(".main > .nm"), o = el.querySelector(".main > input");
      return (f ? f.value : t ? t.textContent : o ? o.value : "") === n;
    }), [sel, name]);
    if (i < 0) return null;
    if (!(await page.locator(sel).nth(i).evaluate((el) => el.classList.contains("open")))) { await page.locator(sel).nth(i).locator(".caret").first().click(); await sleep(300); }
    return page.locator(sel).nth(i);
  };
  /* the row's first parameter: its arrow and the line behind it */
  const lineState = (row1) => row1.evaluate((el) => {
    const p = el.querySelector(".det .prm:not(.prm-head)"), a = p && p.querySelector(".more"), l = p && p.nextElementSibling;
    const v = (c) => { const i = l && l.querySelector(c); return i ? i.value : null; };
    return { arrow: a ? a.textContent : null, set: !!a && a.classList.contains("set"), title: a ? a.title : "",
      shown: !!l && l.classList.contains("prm-more") && l.style.display !== "none",
      labels: l ? [...l.querySelectorAll("label")].map((x) => x.textContent) : [], cls: v(".pcls"), min: v(".pmin"), max: v(".pmax") };
  });
  /* the same row with the line opened where it is hidden (the list may have been built again) */
  const lineOf = async (list, name) => {
    const row1 = await rowOf(list, name);
    if (row1 && !(await lineState(row1)).shown) { await row1.locator(".det .prm:not(.prm-head) .more").first().click(); await sleep(200); }
    return row1;
  };
  const fld = (row1, c) => row1.locator(".det .prm-more " + c).first();
  /* Apply, and the unit's answer to that very table (a toast of the Apply before may still be on the page) */
  const applyPut = async () => {
    const [resp] = await Promise.all([
      page.waitForResponse((rs) => rs.request().method() === "PUT" && /\/api\/autopid\/config/.test(rs.url()), { timeout: 15000 }).catch(() => null),
      page.locator("button.btn.pri", { hasText: /^Apply Configuration$/ }).last().click(),
    ]);
    await sleep(800);
    return !!resp && resp.status() === 200;
  };
  const onUnit = async (kind, name) => { const cfg = await getJ("/api/autopid/config"); const x = ((cfg && cfg[kind]) || []).find((y) => y.name === name); return x && x.parameters ? x.parameters[0] : null; };
  /* what a parameter shows in `secs` seconds, a look a second: its values and the
     time stamps of its readings (the unit lists a parameter it has no value for with
     null). A reading asked from the table before is not stored after the table
     changed (the tables' generation, testing/tablechange.md, 2026-12-11), so a
     parameter the new table lets no reading through shows none at all */
  const watch = async (name, secs) => {
    const seen = [], stamps = new Set(); let listed = false;
    for (let i = 0; i < secs; i++) {
      const a = await getJ("/api/autopid"); const p = ((a && a.params) || []).find((x) => x.name === name);
      const has = !!p && p.value !== null && p.value !== undefined;
      if (p) listed = true;
      if (has) { seen.push(p.value); stamps.add(p.ts_us); }
      await sleep(1000);
    }
    return { listed, seen: seen.slice(0, 3), stamps: [...stamps] };
  };

  /* ---- p8: a CAN filter's parameter ---- */
  {
    let nf = await rowOf("flt", "NewFilter");
    let s = nf ? await lineState(nf) : {};
    check("p8: a CAN filter's parameter row ends in an arrow, closed and not marked, with nothing of the line in the page yet",
      s.arrow === "▸" && s.set === false && s.shown === false && s.cls === null, s);
    nf = await lineOf("flt", "NewFilter");
    s = await lineState(nf);
    check("p8: the arrow opens a line with Class, Min and Max, empty",
      s.arrow === "▾" && s.shown && s.labels.join() === "Class,Min,Max" && s.cls === "" && s.min === "" && s.max === "", s);
    await type(fld(nf, ".pcls"), "Speed"); await type(fld(nf, ".pmin"), "0"); await type(fld(nf, ".pmax"), "250");
    s = await lineState(nf);
    check("p8: the class reads in lower case, the arrow is marked and its tooltip names the three",
      s.cls === "speed" && s.set && /: Class speed, Min 0, Max 250$/.test(s.title), s);
    check("p8: Apply Configuration is taken by the unit", await applyPut());
    let p = await onUnit("filters", "NewFilter");
    check("p8: the unit's table carries the class and the limits as numbers, the rest of the parameter as it was",
      !!p && p.name === "NewFilter" && p.expression === "[B4:B5]/98" && p.unit === "km/h" && p.class === "speed" && p.min === 0 && p.max === 250, p);
    const t0 = Date.now();
    const inside = await waitValue("NewFilter", 60, 15), took = Math.round((Date.now() - t0) / 1000);
    check("p8: 60 is inside 0 to 250: the unit goes on reading the filter", inside === 60, { value: inside, after_s: took });

    nf = await lineOf("flt", "NewFilter");
    s = await lineState(nf);
    check("p8: after Apply the line shows what the unit stored", s.cls === "speed" && s.min === "0" && s.max === "250", s);
    await shot("p8_line");
    await type(fld(nf, ".pmax"), "50");
    check("p8: with Max 50 Apply is taken", await applyPut());
    p = await onUnit("filters", "NewFilter");
    const speed = await waitValue("FLT_SPEED", 60, 15);
    const w = await watch("NewFilter", 12);
    check("p8: 60 is above Max 50: the unit takes no reading of it in 12 s, not one asked before the table changed either, while the vehicle's filter on the same frame reads 60",
      !!p && p.max === 50 && p.min === 0 && speed === 60 && w.listed && (await value("FLT_SPEED")) === 60 &&
      w.stamps.length === 0,
      { stored: p, FLT_SPEED: speed, NewFilter: w, with_max_250_it_came_after_s: took });

    nf = await lineOf("flt", "NewFilter");
    await type(fld(nf, ".pmax"), "");
    check("p8: with Max emptied Apply is taken", await applyPut());
    p = await onUnit("filters", "NewFilter");
    check("p8: the key is gone from the unit's table, the class and Min stay", !!p && !("max" in p) && p.min === 0 && p.class === "speed", p);
    check("p8: the unit reads the filter again", (await waitValue("NewFilter", 60, 15)) === 60, await value("NewFilter"));
    s = await lineState(await lineOf("flt", "NewFilter"));
    check("p8: the arrow stays marked for the class and Min", s.set && /: Class speed, Min 0$/.test(s.title) && s.max === "", s);
    await shot("p8_class_min_max");
  }

  /* ---- p9: the standard PID ---- */
  await tab("Standard PIDs");
  {
    let sr = await lineOf("pid", "EngineRPM");
    let s = sr ? await lineState(sr) : {};
    check("p9: the standard PID's parameter has the line too", !!sr && s.shown && s.labels.join() === "Class,Min,Max", s);
    const before = await onUnit("pids", "EngineRPM");
    await type(fld(sr, ".pmin"), "100000");
    check("p9: with Min 100000 Apply is taken", await applyPut());
    let p = await onUnit("pids", "EngineRPM");
    check("p9: the unit's table carries Min 100000 on the standard PID", !!p && p.min === 100000, p);
    check("p9: the engine speed is below it: the unit sets the value to the limit (a standard PID is not dropped)",
      (await waitValue("EngineRPM", 100000, 25)) === 100000, await value("EngineRPM"));
    await shot("p9_standard");
    sr = await lineOf("pid", "EngineRPM");
    await type(fld(sr, ".pmin"), "");
    check("p9: with Min emptied Apply is taken", await applyPut());
    p = await onUnit("pids", "EngineRPM");
    /* the FIRST value the unit shows after the table is the car's own: a reading
       asked from the table before (still held to the old limit) is not stored
       (testing/tablechange.md; until 2026-12-11 the first one could be 100000) */
    let rpm, secs = 0;
    for (; secs < 25; secs++) { rpm = await value("EngineRPM"); if (typeof rpm === "number") break; await sleep(1000); }
    check("p9: the parameter is on the unit as it was before, and the first value after the table is the car's own",
      !!p && JSON.stringify(p) === JSON.stringify(before) && typeof rpm === "number" && rpm < 100000, { stored: p, before, first_value: rpm, after_s: secs });
  }
} catch (e) {
  check("the page leg ran to its end", false, String(e && e.message || e).slice(0, 300));
  await shot("error");
}
check("p7: no page error", pageErrors.length === 0, pageErrors.slice(0, 3));
await b.close();
console.log(failed ? "PAGE LEG FAIL" : "PAGE LEG PASS");
process.exit(failed ? 1 : 0);
