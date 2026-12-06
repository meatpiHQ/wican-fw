/* Probe (2026-12-05): the Bluetooth pairing window (ble_manager, GET /api/ble,
   POST /api/ble/pairing). A new phone pairs only while pairing is open. On
   Settings > Bluetooth a row under the passkey says whether pairing is open,
   counts the opening down and lets the owner open or close it, without
   staging anything; it is not there while Bluetooth is off or on a firmware
   without the window. The window's length and "Open pairing by itself" are
   advanced settings. The Submit dialog says what a change of them means for
   the data, and the security log has words for an opening. Runs over the mock
   API: `python make_preview.py --fresh && node probe_pairing_window.mjs`
   -> `PAIRING WINDOW PROBE PASS`. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function load(ble, mockBle) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/#/settings/bluetooth",
    pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = { ble };
      if (mockBle) { w.__mockBle = mockBle; }
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
    },
  });
  return { w: dom.window, d: () => dom.window.document, errs };
}

/* visible through its ancestors too: cards fold by hiding a wrapper, not each row */
const shown = (el) => { if (!el) return false; for (let e = el; e && e.id !== "view"; e = e.parentElement) { if (e.style && e.style.display === "none") return false; } return true; };

function on(w, d) {
  const $ = (sel) => d().querySelector(sel);
  const note = () => $('#view [data-key="ble_pair_note"]');
  const card = () => note() && note().closest(".section");
  const row = (k) => card() && card().querySelector('.frow[data-key="' + k + '"]');
  const fire = (el, type) => el.dispatchEvent(new w.Event(type, { bubbles: true }));
  const type = (k, v) => { const el = row(k).querySelector("input"); el.value = v; fire(el, "input"); fire(el, "change"); };
  const flip = (k, v) => { const el = row(k).querySelector('input[type="checkbox"]'); el.checked = v; fire(el, "change"); };
  const advBtn = () => [...card().querySelectorAll("button")].find((b) => /(Show|Hide) advanced/.test(b.textContent));
  const act = (name) => card().querySelector('button[data-act="' + name + '"]');
  const buttons = () => [...note().querySelectorAll("button[data-act]")].map((b) => b.textContent.trim());
  const modalBtn = (re) => [...d().querySelectorAll("#modal-root .acts button")].find((b) => re.test(b.textContent));
  /* Submit as far as its dialog: the notes under "What this changes for your data", then Cancel */
  const notes = async () => {
    $("#submitbtn").click(); await sleep(400);
    const blk = d().querySelector("#modal-root [data-protect]");
    const out = blk ? [...blk.querySelectorAll("[data-pnote]")].map((n) => ({ kind: n.dataset.pnote, what: n.querySelector("b").textContent, text: n.textContent })) : [];
    const no = modalBtn(/Cancel/); if (no) no.click();
    await sleep(200);
    return out;
  };
  const toasts = () => [...d().querySelectorAll("#toasts .toast")].map((t) => t.textContent.trim());
  return { $, note, card, row, type, flip, advBtn, act, buttons, notes, toasts,
    text: () => note().textContent.replace(/\s+/g, " ").trim(),
    posts: () => (w.__mockState.blePairing || []).slice(),
    staged: () => w.eval("store").pending.get("ble_manager"), count: () => w.eval("store").count() };
}
const find = (list, re) => list.find((n) => re.test(n.what));

(async () => {
  /* ---- 1. Bluetooth runs, pairing is closed: the row, its button, the opening, the closing ---- */
  {
    const { w, d, errs } = load({ enabled: true });
    await sleep(1400);
    const p = on(w, d);
    const st = await (await w.fetch("/api/ble")).json();
    check("the device says pairing is closed and an opening lasts 300 s", st.pairing_enabled === false && st.pairing_left_s === 0 && st.pairing_window_s === 300, st);
    check("closed: the row is there, right under the passkey's notes, as a plain note (no warning)",
      shown(p.note()) && !p.note().classList.contains("warn") && p.note().previousElementSibling.dataset.key === "ble_guard_note", p.note() && p.note().className);
    check("closed: it says that a new phone pairs only while pairing is open, and that a paired phone connects as before",
      /A new phone can pair only while pairing is open\. A phone that is already paired connects as before\./.test(p.text()), p.text());
    check("closed: one button, Pair a new device, on the right",
      p.buttons().length === 1 && p.buttons()[0] === "Pair a new device" && /flex-end/.test(p.act("ble-pair-open").parentElement.getAttribute("style") || ""), p.buttons());
    const info = p.note().querySelector("button:not([data-act])");
    check("closed: the rest is in an info bubble (About pairing)", !!info && /About pairing/.test(info.getAttribute("aria-label") || info.getAttribute("title") || info.textContent), info && info.outerHTML.slice(0, 120));
    check("opening the page staged nothing and asked the device to open nothing", p.count() === 0 && p.posts().length === 0, p.posts());

    p.act("ble-pair-open").click(); await sleep(500);
    check("Pair a new device: one POST with open true", p.posts().length === 1 && p.posts()[0] === true, p.posts());
    check("open: the row counts the opening down from 5 minutes", /^Pairing is open for (5 min 00 s|4 min 5\d s): connect with the phone and type the passkey\. The first phone that pairs closes it\./.test(p.text()), p.text());
    check("open: one button, Close pairing, on the right",
      p.buttons().length === 1 && p.buttons()[0] === "Close pairing" && /flex-end/.test(p.act("ble-pair-close").parentElement.getAttribute("style") || ""), p.buttons());
    check("open: a toast says for how long", p.toasts().some((t) => /^Pairing is open for 5 min$/.test(t)), p.toasts());
    const a = p.note().querySelector("[data-pairleft]").textContent;
    await sleep(2300);
    const b = p.note().querySelector("[data-pairleft]").textContent;
    const secs = (s) => { const m = /^(?:(\d+) min )?(\d+) s$/.exec(s); return m ? Number(m[1] || 0) * 60 + Number(m[2]) : -1; };
    check("open: the time runs down by itself, second by second", secs(a) - secs(b) >= 2 && secs(a) - secs(b) <= 4, [a, b]);
    check("open: nothing is staged by the button", p.count() === 0 && !p.staged());

    p.act("ble-pair-close").click(); await sleep(500);
    check("Close pairing: one POST with open false", p.posts().length === 2 && p.posts()[1] === false, p.posts());
    check("closed again: the row and its button are the closed ones", /A new phone can pair only while pairing is open/.test(p.text()) && p.buttons()[0] === "Pair a new device", p.text());
    check("closed again: a toast says so", p.toasts().some((t) => /^Pairing is closed$/.test(t)), p.toasts());

    /* the advanced settings */
    check("the window's length and Open pairing by itself are not on the plain card", !shown(p.row("pairing_window_min")) && !shown(p.row("pairing_at_boot")));
    p.advBtn().click(); await sleep(200);
    check("Show advanced: Pairing window (minutes), 5", shown(p.row("pairing_window_min")) && /^Pairing window \(minutes\)/.test(p.row("pairing_window_min").querySelector("label").textContent.trim()) &&
      p.row("pairing_window_min").querySelector("input").value === "5", p.row("pairing_window_min") && p.row("pairing_window_min").textContent.slice(0, 60));
    check("Show advanced: Open pairing by itself, on", shown(p.row("pairing_at_boot")) && /^Open pairing by itself/.test(p.row("pairing_at_boot").querySelector("label").textContent.trim()) &&
      p.row("pairing_at_boot").querySelector('input[type="checkbox"]').checked === true);
    check("Show advanced: the pairing row stays", shown(p.note()));

    /* what a change of the window means for the data: the Submit dialog */
    p.type("pairing_window_min", "0"); await sleep(150);
    let ns = await p.notes();
    let n = find(ns, /^Bluetooth pairing will always be open\.$/);
    check("window 5 to 0: the Submit dialog says pairing will always be open, in the warning colours, and why that matters",
      !!n && n.kind === "lower" && /Anybody in radio range can try the passkey at any time/.test(n.text), ns);
    p.type("pairing_window_min", "5"); await sleep(150);
    p.flip("bonding", false); await sleep(150);
    ns = await p.notes();
    n = find(ns, /^Bluetooth will not remember paired phones, so pairing will always be open\.$/);
    check("Remember paired devices off: the Submit dialog says that pairing will always be open then", !!n && n.kind === "lower", ns);
    p.flip("bonding", true); await sleep(150);
    p.type("passkey", "654321"); await sleep(150);
    ns = await p.notes();
    n = find(ns, /^The Bluetooth passkey changes\.$/);
    check("a new passkey: the note says that pairing is open for 5 min after the restart",
      !!n && /has to pair again with the new passkey\. Pairing is open for 5 min after the restart; later you open it on the Bluetooth settings or with a short press of the button on WiCAN\./.test(n.text), ns);
    check("no error on the page", errs.length === 0, errs.slice(0, 2));
    w.close();
  }

  /* ---- 2. an opening that is on when the page loads ends by itself ---- */
  {
    const { w, d } = load({ enabled: true }, { pairing: { open: true, left_s: 3 } });
    await sleep(1400);
    const p = on(w, d);
    check("open as found: the row counts the seconds that are left", /^Pairing is open for [0-3] s:/.test(p.text()) && p.buttons()[0] === "Close pairing", p.text());
    await sleep(4200);
    check("its time is over: the row asked the device and shows the closed state, without a click",
      /A new phone can pair only while pairing is open/.test(p.text()) && p.buttons()[0] === "Pair a new device" && p.posts().length === 0, p.text());
    w.close();
  }

  /* ---- 3. no window (0 minutes): pairing is always open ---- */
  {
    const { w, d } = load({ enabled: true, pairing_window_min: 0 }, { pairing: { open: true } });
    await sleep(1400);
    const p = on(w, d);
    const st = await (await w.fetch("/api/ble")).json();
    check("no window: the device says open, with no end", st.pairing_enabled === true && st.pairing_left_s === 0 && st.pairing_window_s === 0, st);
    check("no window: the row says pairing is always open and what that means, and offers Close pairing",
      shown(p.note()) && /^Pairing is always open: no pairing window is set\. Anybody in radio range can try the passkey\./.test(p.text()) && p.buttons()[0] === "Close pairing", p.text());
    p.advBtn().click(); await sleep(200);
    p.type("pairing_window_min", "5"); await sleep(150);
    const ns = await p.notes();
    const n = find(ns, /^Bluetooth pairing will be open only in the pairing window \(5 min\)\.$/);
    check("window 0 to 5: the Submit dialog says so, as a plain note", !!n && n.kind === "other" && /Phones that are paired connect as before/.test(n.text), ns);
    w.close();
  }

  /* ---- 4. Bluetooth off: no row; switching it on says what the window does ---- */
  {
    const { w, d } = load({ enabled: false });
    await sleep(1400);
    const p = on(w, d);
    check("Bluetooth off: no pairing row", !!p.note() && !shown(p.note()));
    p.flip("enabled", true); await sleep(150);
    p.type("passkey", "421337"); await sleep(150);
    check("switched on but not saved: still no pairing row (the device does not run Bluetooth yet)", !shown(p.note()));
    let ns = await p.notes();
    let n = find(ns, /^Bluetooth is switched on\.$/);
    check("switching Bluetooth on: the Submit dialog says that pairing is open for 5 min after the restart, and how it is opened later",
      !!n && n.kind === "lower" && /Pairing is open for 5 min after the restart; later you open it on the Bluetooth settings or with a short press of the button on WiCAN\./.test(n.text), ns);
    p.advBtn().click(); await sleep(200);
    p.flip("pairing_at_boot", false); await sleep(150);
    ns = await p.notes();
    n = find(ns, /^Bluetooth is switched on\.$/);
    check("with Open pairing by itself off: the note says pairing stays closed until it is opened",
      !!n && /Pairing stays closed until you open it on the Bluetooth settings or with a short press of the button on WiCAN\./.test(n.text), ns);
    w.close();
  }

  /* ---- 5. the device refuses (Bluetooth went off behind the page) ---- */
  {
    const { w, d } = load({ enabled: true });
    await sleep(1400);
    const p = on(w, d);
    w.__mockSettings.ble_manager.values.enabled = false;
    p.act("ble-pair-open").click(); await sleep(500);
    check("a refusal: the device's words are in a toast", p.toasts().some((t) => /^Not opened: .*Bluetooth is off/.test(t)), p.toasts());
    check("a refusal: the row is gone with Bluetooth, nothing is staged", !shown(p.note()) && p.count() === 0);
    w.close();
  }

  /* ---- 6. a firmware without the window: no row ---- */
  {
    const { w, d } = load({ enabled: true }, { no_window: true });
    await sleep(1400);
    const p = on(w, d);
    const st = await (await w.fetch("/api/ble")).json();
    check("a firmware without the window: /api/ble has no pairing_left_s", st.pairing_left_s === undefined && st.pairing_enabled === true, st);
    check("a firmware without the window: no pairing row", !!p.note() && !shown(p.note()));

    /* ---- 7. the security log's words ---- */
    check("the security log has words for an opening", w.eval("SECLOG_WORDS.ble_pairing") === "Bluetooth pairing opened");
    check("... and says what it meant for the data", /a phone in radio range that was given the passkey could pair/.test(w.eval('seclogEffect({event:"ble_pairing",detail:"5 min"})')));
    w.close();
  }

  console.log(fails ? `PAIRING WINDOW PROBE FAIL (${fails})` : "PAIRING WINDOW PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
