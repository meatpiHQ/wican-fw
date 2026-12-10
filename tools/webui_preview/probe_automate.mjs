/* Interaction probe for the reworked Automate + Rules pages. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const errs = [];
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0,300)));

const dom = new JSDOM(html, {
  runScripts: "dangerously", url: "http://wican.local/#/automate",
  pretendToBeVisual: true, virtualConsole: vc,
  beforeParse(w) {
    w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
    w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
  },
});
const w = dom.window, d = () => w.document;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const check = (n, ok) => { console.log((ok ? "PASS " : "FAIL ") + n); if (!ok) process.exitCode = 1; };

(async () => {
  await sleep(900);
  const cards = [...d().querySelectorAll(".section")];
  const titles = cards.map((c) => (c.querySelector("h3") || {}).textContent || "");
  /* tabbed page (2026-09-05/06): Settings -> Parameters -> Data destinations -> Home Assistant */
  const tabs = [...d().querySelectorAll(".subtabs .subtab")].map((a) => a.textContent.trim());
  check("tab order Settings->Parameters->Data destinations->Home Assistant (" + tabs.join(",") + ")",
    JSON.stringify(tabs) === JSON.stringify(["Settings", "Parameters", "Data destinations", "Home Assistant"]));
  check("first card is Automate settings", /Automate settings/.test(titles[0] || ""));
  /* advanced fields must appear BELOW the essentials, not interleaved */
  const haCard = cards.find((c) => /Home Assistant/.test((c.querySelector("h3") || {}).textContent));
  const haKeys = [...haCard.querySelectorAll(".frow[data-key]")].map((r) => r.dataset.key);
  check("advanced rows sorted below essentials (HA card)",
    haKeys.indexOf("url") > haKeys.indexOf("data_mode") && haKeys.indexOf("manual_override") > haKeys.indexOf("interval_s"));
  check("no stray null in webhook stats", !/\bnull\b/.test(haCard.textContent));
  /* rev + rev_sum (2026-11-14, settings in the reply to a push): the revision Home Assistant gave the webhook
     settings is written by its registration or its reply, never by a person. The card shows no row for either;
     the values stay in the object the card stages, so a save sends them back unchanged */
  const haSchema = Object.keys(w.__mockSettings.ha_webhooks.schema.properties);
  check("HA card: the schema has rev and rev_sum, the card has no row for them (" + haKeys.join(",") + ")",
    haSchema.includes("rev") && haSchema.includes("rev_sum") &&
    !haKeys.includes("rev") && !haKeys.includes("rev_sum") && haKeys.includes("interval_s") && haKeys.includes("cli"));
  const pollingRows = [...cards[0].querySelectorAll(".frow[data-key]")];
  const visible = pollingRows.filter((r) => r.style.display !== "none").map((r) => r.dataset.key);
  check("polling essentials only (" + visible.join(",") + ")",
    visible.length <= 6 && visible.includes("enabled") && !visible.includes("std_init"));
  const allPollingKeys = pollingRows.map((r) => r.dataset.key);
  check("PID-group / vehicle keys are NOT on the Polling card",
    !["std_enabled", "std_init", "std_protocol", "custom_init", "specific_init", "vehicle"].some((k) => allPollingKeys.includes(k)));
  /* 2026-12-11 (GitHub issue #1109): the car's-bus filters read by the CAN interface are one setting, behind
     "Show advanced". The two settings of the OBD chip listening on a second bus (components pull request 21,
     not taken) are not on the page */
  const fvc = cards[0].querySelector('.frow[data-key="filters_via_can"]');
  check("\"Read main-bus filters with the CAN interface\" is on the card behind Show advanced, and no park setting",
    !!fvc && !visible.includes("filters_via_can") && /Read main-bus filters with the CAN interface/.test(fvc.textContent) &&
    !allPollingKeys.some((k) => /^park_/.test(k)));
  check("pause threshold is the 3-way choice (sleep voltage / custom / never)",
    [...cards[0].querySelectorAll("select option")].some((o) => /sleep voltage/.test(o.textContent)) &&
    !!cards[0].querySelector('input[type="range"][min="12"][max="14.5"][step="0.1"]'));
  const stdProto = d().querySelector('.frow[data-key="std_protocol"]');
  check("std protocol/init rows head the Standard PIDs pane", !!stdProto && !cards[0].contains(stdProto) &&
    !!d().querySelector('.frow[data-key="std_init"]') && !!d().querySelector('.frow[data-key="std_enabled"]'));
  /* the protocol a person may pin (2026-11-12): the five pre-CAN ones beside the four CAN
     ones, each with its name and its ELM number, the K-line ones with their init */
  const protoOpts = stdProto ? [...stdProto.querySelectorAll("select option")].map((o) => o.value + "=" + o.textContent.trim()) : [];
  check("std protocol: Automatic and the nine legislated protocols, named (" + protoOpts.length + " options)",
    protoOpts.length === 10 && protoOpts.map((o) => o.split("=")[0]).join("") === "0123456789" &&
    /^1=SAE J1850 PWM.*protocol 1/.test(protoOpts[1]) && /^2=SAE J1850 VPW.*protocol 2/.test(protoOpts[2]) &&
    /^3=ISO 9141-2, K-line with 5 baud init \(protocol 3\)$/.test(protoOpts[3]) && /^4=ISO 14230-4 KWP.*5 baud init.*protocol 4/.test(protoOpts[4]) &&
    /^5=ISO 14230-4 KWP.*fast init.*protocol 5/.test(protoOpts[5]) && /^6=CAN 11-bit 500 kbit\/s/.test(protoOpts[6]) && /^9=CAN 29-bit 250 kbit\/s/.test(protoOpts[9]));
  check("std protocol: no raw number left as an option's text", protoOpts.every((o) => !/^(\d)=$/.test(o)));
  check("no per-card 'Submit to apply' badges", ![...d().querySelectorAll(".chip")].some((c) => /Submit to apply/.test(c.textContent)));
  check("live badge present", d().body.textContent.includes("Applies live"));
  /* parameters are collapsible: hidden by default, caret expands */
  const expandAll = async () => {
    for (const b of [...d().querySelectorAll("button")].filter((x) => x.textContent.trim().startsWith("▸"))) b.click();
    await sleep(120);
  };
  check("parameters collapsed by default", !d().querySelector('input[placeholder="(B2*256+B3)/4"]') &&
    [...d().querySelectorAll("button")].some((b) => b.textContent.trim().startsWith("▸")));
  await expandAll();
  check("expression column present after expand", !!d().querySelector('input[placeholder="(B3*256+B4)/4"]'));
  check("unit column present after expand", !!d().querySelector('input[placeholder="rpm"]'));
  check("destinations cycle in seconds (the Every column, 2026-11-08)", !!d().querySelector(".dest-hdr") && /Every/.test(d().querySelector(".dest-hdr").textContent) && /Status/.test(d().querySelector(".dest-hdr").textContent));
  check("destinations enable switch + type select", (() => {
    const dest = cards.find((c) => /destinations/i.test((c.querySelector("h3") || {}).textContent));
    return dest && dest.querySelectorAll(".switch").length >= 2 && dest.querySelectorAll("select").length >= 3 &&
      [...dest.querySelectorAll("button")].some((b) => b.textContent.trim() === "Test");
  })());
  /* scan flow: click Scan PIDs -> wait past mock 2.5 s -> results modal */
  const scanBtn = [...d().querySelectorAll("button")].find((b) => b.textContent.trim() === "Scan PIDs");
  check("scan button exists", !!scanBtn);
  scanBtn.click();
  await sleep(4500);
  const modalTxt = (d().querySelector("#modal-root") || {}).textContent || "";
  check("scan results modal with PIDs", /supported PIDs reported/.test(modalTxt) && /Engine RPM/.test(modalTxt));
  /* 2026-09-22: nothing is ticked by default; the user picks the PIDs.
     Already-configured rows are disabled so they cannot be re-added. */
  const firstBoxes = [...d().querySelectorAll('#modal-root input[type="checkbox"]')];
  check("scan results start unticked", firstBoxes.length > 0 && firstBoxes.every((b) => !b.checked));
  check("already-configured scan rows are disabled",
    firstBoxes.some((b) => b.disabled) && firstBoxes.some((b) => !b.disabled));
  const stdSpans = () => [...d().querySelectorAll("span")].map((s) => s.textContent);
  const addSel = [...d().querySelectorAll("#modal-root button")].find((b) => b.textContent === "Add selected");
  check("add-selected action", !!addSel);
  if (addSel) addSel.click();
  await sleep(200);
  check("add with nothing ticked adds nothing", !stdSpans().includes("Intake MAP") && !d().querySelector("#modal-root .modal"));
  scanBtn.click();
  await sleep(4500);
  [...d().querySelectorAll('#modal-root input[type="checkbox"]')].forEach((b) => { if (!b.disabled) b.checked = true; });
  const addSel2 = [...d().querySelectorAll("#modal-root button")].find((b) => b.textContent === "Add selected");
  if (addSel2) addSel2.click();
  await sleep(200);
  check("ticked rows merged into table (dedup respected)",
    stdSpans().includes("Intake MAP") && stdSpans().filter((t) => t === "010C1").length === 1);
  check("std names/commands are read-only text",
    ![...d().querySelectorAll("input")].some((i) => i.value === "Intake MAP" || i.value === "010C1"));
  /* dedup regression: re-open Last Scan Results and re-add, no dup rows */
  const lastBtn = [...d().querySelectorAll("button")].find((b) => b.textContent === "Last Scan Results");
  if (lastBtn) {
    lastBtn.click(); await sleep(300);
    const boxes = [...d().querySelectorAll('#modal-root input[type="checkbox"]')];
    boxes.forEach((b) => { b.checked = true; });
    const addAgain = [...d().querySelectorAll("#modal-root button")].find((b) => b.textContent === "Add selected");
    if (addAgain) addAgain.click();
    await sleep(200);
  }
  check("re-adding scan results does not duplicate", stdSpans().filter((t) => t === "010C1").length === 1);
  /* vehicle-specific tab (2026-09-17): ONE Vehicle profile row + Choose
     profile dialog; picking only stages (no PUT until Apply) */
  const segBtns = [...d().querySelectorAll(".seg button")];
  check("four parameter tabs", segBtns.length >= 4 && segBtns.some((b) => b.textContent === "Custom PIDs"));
  /* Groups between Custom and Raw since 2026-12-03 (probe_groups.mjs) */
  check("tab order Standard->Vehicle->Custom->Groups->Raw",
    JSON.stringify(segBtns.slice(0, 5).map((b) => b.textContent)) ===
    JSON.stringify(["Standard PIDs", "Vehicle Specific", "Custom PIDs", "Groups", "Raw Config"]));
  const vehBtn = segBtns.find((b) => b.textContent === "Vehicle Specific");
  vehBtn.click();
  await sleep(400);
  const origFetch = w.fetch; let cfgPuts = 0;
  w.fetch = (u, o) => { if (o && o.method === "PUT" && /\/api\/autopid\/config/.test(String(u))) cfgPuts++; return origFetch(u, o); };
  const vehRowEl = d().querySelector('.frow[data-key="vehicle"]');
  check("Vehicle profile row heads the pane (renamed from Vehicle)",
    !!vehRowEl && /Vehicle profile/.test((vehRowEl.querySelector("label") || {}).textContent || "") &&
    !!d().querySelector('.frow[data-key="specific_init"]') && !!d().querySelector('.frow[data-key="specific_enabled"]'));
  check("no Your car dropdown any more",
    ![...d().querySelectorAll("select")].some((s) => [...s.options].some((o) => /Select your vehicle|Ioniq2017/.test(o.textContent))) &&
    ![...d().querySelectorAll(".frow>label")].some((l) => l.textContent.trim() === "Your car"));
  const chooseBtn = vehRowEl && [...vehRowEl.querySelectorAll("button")].find((b) => /Choose profile/.test(b.textContent));
  check("Choose profile button next to the field", !!chooseBtn);
  const vehInput = () => d().querySelector('.frow[data-key="vehicle"] input');
  const initInput = () => d().querySelector('.frow[data-key="specific_init"] input');
  const modalEl = () => d().querySelector("#modal-root");
  const deviceName = (vehInput() || {}).value;
  if (chooseBtn) {
    chooseBtn.click();
    await sleep(600);   /* the mock serves vehicle_profiles.json: 4 cars (the Leaf ZE1 since 2026-10-27) */
    /* Option A (2026-09-17): makes left, models right, no PID/parameter counts */
    check("picker dialog opens with the makes of the fetched list (models wait for a make)",
      /Choose a vehicle profile/.test(modalEl().textContent) && modalEl().querySelectorAll(".vp-make").length === 4 &&
      modalEl().querySelectorAll(".vp-row").length === 0 && /Pick a make/.test(modalEl().textContent) &&
      /4 profiles, fetched/.test(modalEl().textContent) && !/parameters/.test(modalEl().textContent));
    const okBtn = [...modalEl().querySelectorAll(".acts button")].find((b) => /Use this profile/.test(b.textContent));
    check("Use this profile disabled until a model is selected", !!okBtn && okBtn.disabled === true);
    modalEl().querySelectorAll(".vp-make")[1].click(); await sleep(50);
    check("clicking a make lists its models", /Hyundai · 1 profile/.test(modalEl().textContent) &&
      modalEl().querySelectorAll(".vp-row").length === 1 && /Ioniq2017/.test(modalEl().querySelector(".vp-row").textContent) && okBtn.disabled === true);
    check("Fetch latest lives in the dialog", [...modalEl().querySelectorAll("button")].some((b) => /Fetch latest/.test(b.textContent)));
    check("footer names the profile on the device", new RegExp("On this device now: " + deviceName).test(modalEl().textContent));
    const search = modalEl().querySelector(".vp-search input");
    search.value = "ioniq"; search.dispatchEvent(new w.Event("input"));
    await sleep(50);
    check("search narrows makes + models and auto-selects a single match (1 of 3)",
      modalEl().querySelectorAll(".vp-make").length === 1 && modalEl().querySelectorAll(".vp-row").length === 1 &&
      /Ioniq2017/.test(modalEl().querySelector(".vp-row").textContent) && /1 of 4 profiles match/.test(modalEl().textContent) &&
      !!modalEl().querySelector(".vp-row mark") && !!modalEl().querySelector(".vp-row.sel .tick") && okBtn.disabled === false);
    okBtn.click();
    await sleep(300);
    check("dialog closed after Use this profile", !modalEl().querySelector(".modal"));
    check("profile staged into the field + init (not applied)",
      (vehInput() || {}).value === "Hyundai: Ioniq2017" && ((initInput() || {}).value || "").length > 0 && cfgPuts === 0);
    const bannerEl = () => [...d().querySelectorAll(".banner.info")].find((b) => /staged|applied/.test(b.textContent) && b.style.display !== "none");
    check("staged banner + Unsaved edits chip",
      !!bannerEl() && /is staged, not applied/.test(bannerEl().textContent) && /Apply Configuration/.test(bannerEl().textContent) &&
      [...d().querySelectorAll(".chip.warn")].some((c) => /Unsaved edits/.test(c.textContent) && c.style.display !== "none"));
    check("no RX Hdr column on vehicle tab", !d().querySelector('input[placeholder="7E8"]'));
    check("drag-drop profile zone on vehicle tab", !!d().querySelector("#view .drop") &&
      [...d().querySelectorAll("label")].some((l) => l.textContent.includes("Choose File")));
    await expandAll();
    const exprs = [...d().querySelectorAll("input")].map((i) => i.value);
    check("profile PIDs imported as published (B39/2 stays, issue #1014)", exprs.some((v) => v === "B39/2") && !exprs.some((v) => v === "B38/2"));
    const vals = [...d().querySelectorAll("input")].map((i) => i.value);
    check("multi-parameter PID grouped: ONE 2101 row, 4 params under it (SOC_BMS renamed SOC_BMS_2 since 2026-10-27: the mock has a hand-made filter of that name and the device refuses a repeat across PIDs and filters)",
      vals.filter((v) => v === "2101").length === 2 && /* cmd + pid-name inputs */
      ["SOC_BMS_2","Charger_Connected","Charging","HV_Charger_Connected"].every((n) => vals.includes(n)));
    /* Discard puts the device's state back */
    const discardBtn = bannerEl() && [...bannerEl().querySelectorAll("button")].find((b) => b.textContent === "Discard");
    check("Discard button on the banner", !!discardBtn);
    if (discardBtn) {
      discardBtn.click(); await sleep(200);
      check("Discard restores name + table, hides the banner",
        (vehInput() || {}).value === deviceName && ![...d().querySelectorAll("input")].some((i) => i.value === "2101") && !bannerEl() &&
        d().querySelector("#submitlabel").textContent === "Saved");
    }
    /* pick again, then Apply: PIDs go, name/init stay staged for Submit */
    chooseBtn.click(); await sleep(200);
    const s2 = modalEl().querySelector(".vp-search input"); s2.value = "ioniq"; s2.dispatchEvent(new w.Event("input")); await sleep(50);
    s2.dispatchEvent(new w.KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true })); await sleep(50);
    check("ArrowDown selects the first match", !!modalEl().querySelector(".vp-row.sel"));
    s2.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true })); await sleep(300);
    check("Enter stages the selection", !modalEl().querySelector(".modal") && (vehInput() || {}).value === "Hyundai: Ioniq2017");
    const applyBtns = [...d().querySelectorAll("button.btn.pri")].filter((b) => b.textContent === "Apply Configuration");
    const applyBtn = applyBtns[applyBtns.length - 1]; /* the seg panes are rebuilt on switch: one Apply button in the DOM */
    let setPuts = 0;
    const f2 = w.fetch; w.fetch = (u, o) => { if (o && o.method === "PUT" && /\/api\/settings\/autopid$/.test(String(u))) setPuts++; return f2(u, o); };
    if (applyBtn) { applyBtn.click(); await sleep(400); }
    const am = modalEl().textContent || "";
    check("Apply PUTs the config once, then offers to save the settings + restart",
      cfgPuts === 1 && setPuts === 0 && /Configuration applied/.test(am) && /take effect after a restart/.test(am) &&
      [...modalEl().querySelectorAll(".acts button")].map((b) => b.textContent).join("|") === "Save, restart later|Save and restart now");
    const later = [...modalEl().querySelectorAll(".acts button")].find((b) => /restart later/.test(b.textContent));
    if (later) { later.click(); await sleep(400); }
    check("Save, restart later: settings PUT once, header Saved, staged banner gone, restart notice on the card",
      setPuts === 1 && d().querySelector("#submitlabel").textContent === "Saved" && !bannerEl() &&
      [...d().querySelectorAll(".banner.warn")].some((b) => /take effect after a restart/.test(b.textContent) && /Restart now/.test(b.textContent)));
    /* the refresh that emptied the fields (Ali, 2026-09-17): leave the page and come back */
    w.location.hash = "#/dashboard"; w.dispatchEvent(new w.Event("hashchange")); await sleep(600);
    w.location.hash = "#/automate/parameters"; w.dispatchEvent(new w.Event("hashchange")); await sleep(900);
    [...d().querySelectorAll(".seg button")].find((b) => b.textContent === "Vehicle Specific").click(); await sleep(400);
    check("after a page reload the profile name + init are still there",
      (vehInput() || {}).value === "Hyundai: Ioniq2017" && ((initInput() || {}).value || "").length > 0);
    check("restart notice survives the reload (device reports pending_reboot)",
      [...d().querySelectorAll(".banner.warn")].some((b) => /take effect after a restart/.test(b.textContent)));
    /* stage an edit again so the unsaved-changes guard below has something to guard */
    const ii = initInput(); if (ii) { ii.value = "ATSP6;"; ii.dispatchEvent(new w.Event("change")); await sleep(100); }
    /* PID init editing + one-shot Test button + Add PID on vehicle tab */
    check("PID init editable on PID row", (await (async () => { await expandAll(); return [...d().querySelectorAll("input")].some((i) => (i.placeholder || "") === "ATSP6;ATSH7E4;"); })()));
    /* 2026-09-17: imported PIDs inherit the group's rate (period_ms 0): the Cycle field shows it as a placeholder, never a bare 0 */
    check("imported PIDs show the group's rate as the Cycle placeholder, not 0",
      [...d().querySelectorAll('input[type="number"]')].some((i) => i.placeholder === "group: 1000 ms" && i.value === "") &&
      ![...d().querySelectorAll('input[type="number"]')].some((i) => i.placeholder === "" && i.value === "0"));
    /* every pane stays in the DOM (built once, toggled): pick the Test of
       the imported 2101 row, not the Standard pane's first row */
    const vehRow = [...d().querySelectorAll(".pidrow")].find((r) => [...r.querySelectorAll("input")].some((i) => i.value === "2101"));
    const testBtn = vehRow ? [...vehRow.querySelectorAll("button")].find((b) => b.textContent === "Test") : null;
    check("Test button present", !!testBtn);
    if (testBtn) {
      testBtn.click(); await sleep(500);
      const tm = (d().querySelector("#modal-root") || {}).textContent || "";
      /* 2026-09-16: the modal shows the exchange (> sent / < received), the payload and the decoded values */
      check("test modal shows sent/received transcript + reply", /Sent \(>\) and received/.test(tm) && /> 2101/.test(tm) && /7EC 10 27/.test(tm));
      check("test modal decodes every parameter in one shot", /Decoded/.test(tm) && /SOC_BMS/.test(tm) && /Charging/.test(tm));
      const closeBtn = [...d().querySelectorAll("#modal-root button")].find((b) => b.textContent === "Close");
      if (closeBtn) { closeBtn.click(); await sleep(150); }
    }
    const addPid = [...d().querySelectorAll("button")].find((b) => b.textContent.includes("Add PID"));
    check("Add PID on vehicle tab", !!addPid);
    if (addPid) {
      addPid.click(); await sleep(150);
      check("new specific PID row appended", [...d().querySelectorAll("input")].some((i) => i.value === "NewPID"));
    }
    /* std/custom sets survive: check the Custom tab still has OilTemp */
    [...d().querySelectorAll(".seg button")].find((b) => b.textContent === "Custom PIDs").click();
    await sleep(250);
    const cust = [...d().querySelectorAll("input")].map((i) => i.value);
    check("custom PIDs survived the import", cust.includes("OilTemp"));
    check("RX Hdr column present on custom tab", !!d().querySelector('input[placeholder="7E8"]'));
  }
  /* Store and forward (2026-11-06): one switch on the HA card stages the
     data_logger keys the backfill needs; the mock's defaults are off. Runs
     after the vehicle flow (it stages another document; the navigation
     guard's Discard below clears both) and judges through the page's own
     surfaces: the row's chips and the Submit button's count and title. */
  {
    const haCard2 = [...d().querySelectorAll(".section")].find((c) => /Home Assistant/.test((c.querySelector("h3") || {}).textContent));
    const sfRow = haCard2 && haCard2.querySelector('.frow[data-sf="1"]');
    check("Store and forward row on the HA card", !!sfRow && /Store and forward/.test(sfRow.textContent));
    const sfInput = sfRow && sfRow.querySelector(".switch input");
    /* textContent glues the pieces ("forwardOffLogs"): read the switch's own label */
    const swText = () => ((sfRow.querySelector(".swl") || {}).textContent || "").trim();
    check("store and forward reads Off on the mock's defaults (sqlite, autopid_log off)",
      !!sfInput && !sfInput.checked && swText() === "Off" && /Not read yet/.test(sfRow.textContent));
    const countOf = () => { const m = /Submit Changes \((\d+)\)/.exec(d().querySelector("#submitlabel").textContent); return m ? Number(m[1]) : 0; };
    const before = countOf();
    if (sfInput) { sfInput.click(); await sleep(200); }
    check("switching it on stages the Logger document (Submit count +1, title names Logger)",
      countOf() === before + 1 && /Logger/.test(d().querySelector("#submitbtn").title));
    check("the chip then reads Logging every sample as jsonl", /Logging every sample as jsonl/.test(sfRow.textContent));
    /* Ali, 2026-11-06 evening: no network rule; with the VPN enabled (the
       mock's vpn_manager is) the row warns that the pull runs over mobile data */
    check("with the VPN enabled the row warns that the pull runs over mobile data too",
      /VPN on: pulls over mobile data too/.test(sfRow.textContent) && /220 KB per parameter/.test(sfRow.textContent));
    if (sfInput) { sfInput.click(); await sleep(200); }
    check("switching it off reads Off again and keeps the document staged", swText() === "Off" && countOf() === before + 1);
    check("the VPN warning goes with the switch", !/VPN on/.test(sfRow.textContent));
  }
  if (errs.length) { console.log('errors so far:'); errs.forEach(e=>console.log('  '+e)); }
  /* rules page: the veh flow staged settings, so the unsaved-changes
     guard modal appears on navigation: choose Discard (authentic UX) */
  w.location.hash = "#/events";
  w.dispatchEvent(new w.Event("hashchange"));
  await sleep(400);
  const guard = [...d().querySelectorAll("#modal-root button")].find((b) => b.textContent === "Discard");
  check("unsaved-changes guard appeared on navigation", !!guard);
  if (guard) { guard.click(); await sleep(150);
    w.location.hash = "#/events"; w.dispatchEvent(new w.Event("hashchange")); }
  await sleep(800);
  const evTxt = d().body.textContent;
  check("rules table lists rules", evTxt.includes("bump_event") && evTxt.includes("dest1"));
  check("auto tag on dest rules", evTxt.includes("·auto"));
  const addRule = [...d().querySelectorAll("button")].find((b) => b.textContent.includes("Add Rule"));
  check("Add Rule button", !!addRule);
  if (addRule) { addRule.click(); await sleep(150); }
  const m2 = (d().querySelector("#modal-root") || {}).textContent || "";
  /* 2026-09-17: the plain-language builder (Trigger / Only if / Then) replaced the When/Do/With JSON modal */
  check("rule builder modal (Trigger/Only if/Then)", /Trigger/.test(m2) && /Only if/.test(m2) && /Then/.test(m2) && !/With/.test(m2));
  /* Store and forward without a usable card (Ali, 2026-11-06): the switch is
     disabled and the chip says why; a second page load per SD scene */
  for (const [scene, words] of [["absent", /no sd card inserted/i], ["exfat", /not readable/i], ["failed", /not answering/i]]) {
    const errs2 = [];
    const vc2 = new VirtualConsole();
    vc2.on("jsdomError", (e) => errs2.push(e.message));
    const dom2 = new JSDOM(html, {
      runScripts: "dangerously", url: "http://wican.local/#/automate/homeassistant",
      pretendToBeVisual: true, virtualConsole: vc2,
      beforeParse(w2) {
        w2.__mockPreset = { sd: scene };
        w2.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
        w2.scrollTo = () => {}; w2.HTMLCanvasElement.prototype.getContext = () => null;
      },
    });
    await sleep(1200);
    const row2 = dom2.window.document.querySelector('.frow[data-sf="1"]');
    const inp2 = row2 && row2.querySelector(".switch input");
    check("store and forward switch disabled with the SD scene " + scene,
      !!inp2 && inp2.disabled && /Unavailable/.test(row2.textContent) && words.test(row2.textContent));
    check("the exfat scene offers the format link, the others do not",
      (scene === "exfat") === !!(row2 && row2.querySelector(".sd-fmt-link")));
    if (errs2.length) { console.log("JS errors (sd " + scene + "):"); errs2.forEach((e) => console.log("  " + e)); process.exitCode = 1; }
    dom2.window.close();
  }
  /* the warning needs the VPN setting: a page load with it off and the
     logger on shows the chips without it */
  {
    const errs3 = [];
    const vc3 = new VirtualConsole();
    vc3.on("jsdomError", (e) => errs3.push(e.message));
    const dom3 = new JSDOM(html, {
      runScripts: "dangerously", url: "http://wican.local/#/automate/homeassistant",
      pretendToBeVisual: true, virtualConsole: vc3,
      beforeParse(w3) {
        w3.__mockPreset = { vpnManager: { enabled: false }, logger: { enabled: true, format: "jsonl", autopid_log: "all" } };
        w3.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
        w3.scrollTo = () => {}; w3.HTMLCanvasElement.prototype.getContext = () => null;
      },
    });
    await sleep(1200);
    const row3 = dom3.window.document.querySelector('.frow[data-sf="1"]');
    check("with the VPN disabled the row carries no VPN warning (the logger on)",
      !!row3 && /Logging every sample as jsonl/.test(row3.textContent) && !/VPN on/.test(row3.textContent));
    if (errs3.length) { console.log("JS errors (vpn off):"); errs3.forEach((e) => console.log("  " + e)); process.exitCode = 1; }
    dom3.window.close();
  }
  if (errs.length) { console.log("JS errors:"); errs.forEach((e) => console.log("  " + e)); process.exitCode = 1; }
  console.log(process.exitCode ? "PROBE FAIL" : "PROBE PASS");
  process.exit(process.exitCode || 0);
})();
