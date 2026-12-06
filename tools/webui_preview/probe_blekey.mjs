/* Probe (2026-12-04): Bluetooth needs a passkey of its owner's, and failed
   pairings cost a growing wait (ble_manager, GET /api/ble, POST
   /api/ble/pairing/reset). On Settings > Bluetooth: a device that still holds
   the factory passkey 123456 says so under the passkey field as soon as
   Bluetooth is switched on, and offers a random one; the device's own refusal
   reaches the user word for word; a device with a passkey of its own shows no
   such note; the note is not lost, and not shown without a reason, when Show
   advanced is toggled; after three failed pairings in a row a second note
   says how long WiCAN waits and lets the owner lift the wait. Runs over the
   mock API: `python make_preview.py --fresh && node probe_blekey.mjs`
   -> `BLE KEY PROBE PASS`. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const DEVICE_WORDS = /Bluetooth needs a passkey of your own: 123456 is the factory passkey, choose another 6-digit number/;

function load(preset, guard) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/#/settings/bluetooth",
    pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = preset;
      if (guard) { w.__mockBle = guard; }
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
    },
  });
  return { w: dom.window, d: () => dom.window.document, errs };
}

/* visible through its ancestors too: cards fold by hiding a wrapper, not each row */
const shown = (el) => { if (!el) return false; for (let e = el; e && e.id !== "view"; e = e.parentElement) { if (e.style && e.style.display === "none") return false; } return true; };

/* the helpers of one loaded page; every row is looked up in the Bluetooth card
   (`enabled` exists on other cards of the page too) */
function on(w, d) {
  const $ = (sel) => d().querySelector(sel);
  const keyNote = () => $('#view [data-key="ble_key_note"]');
  const guardNote = () => $('#view [data-key="ble_guard_note"]');
  const leanNote = () => $('#view [data-key="ble_lean_note"]');
  const card = () => keyNote() && keyNote().closest(".section");
  const row = (k) => card() && card().querySelector('.frow[data-key="' + k + '"]');
  const fire = (el, type) => el.dispatchEvent(new w.Event(type, { bubbles: true }));
  const type = (k, v) => { const el = row(k).querySelector("input"); el.value = v; fire(el, "input"); fire(el, "change"); };
  const pick = (k, v) => { const s = row(k).querySelector("select"); s.value = v; fire(s, "change"); };
  const flip = (k, v) => { const el = row(k).querySelector('input[type="checkbox"]'); el.checked = v; fire(el, "change"); };
  const advBtn = () => [...card().querySelectorAll("button")].find((b) => /(Show|Hide) advanced/.test(b.textContent));
  const act = (name) => card().querySelector('button[data-act="' + name + '"]');
  const modalBtn = (re) => [...d().querySelectorAll("#modal-root .acts button")].find((b) => re.test(b.textContent));
  const nav = async (hash) => { w.location.hash = hash; fire(w, "hashchange"); await sleep(900); };
  /* Submit, through the restart question; the mock keeps the body of the last PUT */
  const save = async () => {
    w.__mockState.lastPut = null;
    $("#submitbtn").click(); await sleep(250);
    const go = modalBtn(/Continue/);
    if (go) { go.click(); }
    await sleep(900);
    return w.__mockState.lastPut;
  };
  const staged = () => w.eval("store").pending.get("ble_manager");
  return { $, keyNote, guardNote, leanNote, card, row, type, pick, flip, advBtn, act, nav, save, staged,
    key: () => row("passkey").querySelector("input"), stored: () => w.__mockSettings.ble_manager.values,
    page: () => d().body.textContent };
}

(async () => {
  /* ---- 1. a device as it leaves the factory: Bluetooth off, the passkey 123456 ---- */
  {
    const { w, d, errs } = load({ ble: { enabled: false } });
    await sleep(1400);
    const p = on(w, d);
    const st = await (await w.fetch("/api/ble")).json();
    check("new device: /api/ble says the stored passkey is the factory one, and no failed pairing",
      st.passkey_factory === true && st.pair_failed === 0 && st.pair_wait_s === 0, st);
    check("new device: the Bluetooth card is there with both notes in it", !!p.card() && !!p.keyNote() && !!p.guardNote());
    check("new device: no note while Bluetooth is off", !shown(p.keyNote()) && !shown(p.guardNote()));
    check("new device: opening the page stages nothing", w.eval("store").count() === 0);

    p.flip("enabled", true); await sleep(150);
    check("switched on: the note says that 123456 is not accepted, as a warning",
      shown(p.keyNote()) && p.keyNote().classList.contains("warn") &&
      /Bluetooth needs a passkey of your own/.test(p.keyNote().textContent) && /123456 is the factory passkey/.test(p.keyNote().textContent),
      p.keyNote().textContent.slice(0, 80));
    check("switched on: the note sits right under the passkey field", p.keyNote().previousElementSibling === p.row("passkey"));
    check("switched on: it offers Suggest a passkey, on the right",
      !!p.act("ble-suggest") && /^Suggest a passkey$/.test(p.act("ble-suggest").textContent.trim()) &&
      /flex-end/.test(p.act("ble-suggest").parentElement.getAttribute("style") || ""));
    check("switched on: the field's help says that the factory code is not accepted, and that a new code unpairs every phone",
      /123456, the factory code, is not accepted while Bluetooth is on/.test(p.row("passkey").textContent) &&
      /A new code unpairs every phone: each one pairs again with it\./.test(p.row("passkey").textContent));
    check("switched on: no pairing note without failed pairings", !shown(p.guardNote()));

    /* Show advanced must not take the notes away (the form's own sync judges rows by the schema's keys) */
    p.advBtn().click(); await sleep(150);
    check("Show advanced: the passkey note stays", shown(p.keyNote()));
    check("Show advanced: the Lean note stays", shown(p.leanNote()));
    p.advBtn().click(); await sleep(150);
    check("Hide advanced: the passkey note stays", shown(p.keyNote()));

    /* a Submit as it is: the device refuses, and its words reach the user */
    let put = await p.save();
    check("Submit with the factory passkey: the device refused it once, nothing was stored",
      w.__mockState.bleKeyRefused === 1 && put === null && p.stored().enabled === false, { refused: w.__mockState.bleKeyRefused, put });
    check("Submit with the factory passkey: the device's words are on the page", DEVICE_WORDS.test(p.page()));
    check("Submit with the factory passkey: the change is still staged, the note still there", !!p.staged() && p.staged().enabled === true && shown(p.keyNote()));

    /* the suggestion */
    p.act("ble-suggest").click(); await sleep(150);
    const first = Number(p.key().value);
    check("Suggest: the field shows a 6-digit number that is not 123456", /^[1-9][0-9]{5}$/.test(p.key().value) && first !== 123456, p.key().value);
    check("Suggest: that number is staged as the passkey", !!p.staged() && p.staged().passkey === first && p.staged().enabled === true, p.staged() && p.staged().passkey);
    check("Suggest: the note is gone", !shown(p.keyNote()));
    const seen = new Set([first]);
    let bad = 0;
    for (let i = 0; i < 40; i++) {
      p.flip("enabled", false); p.flip("enabled", true);   /* the button is in the note: nothing to click while it is hidden */
      p.type("passkey", "123456"); p.act("ble-suggest").click();
      const n = Number(p.key().value);
      if (!(n >= 100000 && n <= 999999) || n === 123456 || p.staged().passkey !== n) { bad++; }
      seen.add(n);
    }
    check("Suggest, 40 more times: always 100000 to 999999, never 123456, always staged", bad === 0, bad);
    check("Suggest: the numbers differ (random, not a constant)", seen.size >= 35, seen.size);

    /* typed by hand */
    p.type("passkey", "123456"); await sleep(100);
    check("typing 123456 brings the note back", shown(p.keyNote()));
    p.type("passkey", "271828"); await sleep(100);
    check("typing another number takes it away", !shown(p.keyNote()));
    put = await p.save();
    check("Submit with a passkey of the owner's: sent as a number with Bluetooth on, and stored",
      !!put && put.component === "ble_manager" && put.body.enabled === true && put.body.passkey === 271828 &&
      p.stored().enabled === true && p.stored().passkey === 271828, put && put.body);
    const st2 = await (await w.fetch("/api/ble")).json();
    check("after the save /api/ble no longer calls the passkey the factory one", st2.passkey_factory === false, st2.passkey_factory);
    check("new device: no page errors", errs.length === 0, errs.slice(0, 2));
    w.close();
  }

  /* ---- 2. a device with a passkey of its owner's ---- */
  {
    const { w, d, errs } = load({ ble: { enabled: true, passkey: 482917 } });
    await sleep(1400);
    const p = on(w, d);
    check("own passkey: no note at load, and the field says unchanged", !shown(p.keyNote()) && p.key().value === "");
    p.advBtn().click(); await sleep(150);
    check("own passkey: Show advanced brings no note", !shown(p.keyNote()) && !shown(p.guardNote()));
    /* under Custom the form shows every row of its own: the notes are not rows of the schema */
    p.pick("ble_ram_profile", "custom"); await sleep(150);
    p.advBtn().click(); await sleep(150); p.advBtn().click(); await sleep(150);
    check("own passkey, memory profile Custom: toggling Show advanced brings no passkey note", !shown(p.keyNote()));
    check("own passkey, memory profile Custom: no pairing note and no Lean note either", !shown(p.guardNote()) && !shown(p.leanNote()));
    p.type("passkey", "123456"); await sleep(100);
    check("own passkey: typing 123456 shows the note", shown(p.keyNote()));
    p.type("passkey", ""); await sleep(100);
    check("own passkey: the field emptied again (the stored one is kept) takes it away", !shown(p.keyNote()) && p.staged().passkey === null);
    check("own passkey: no page errors", errs.length === 0, errs.slice(0, 2));
    w.close();
  }

  /* ---- 3. a device from before the rule: Bluetooth on with 123456 stored ---- */
  {
    const { w, d, errs } = load({ ble: { enabled: true, passkey: 123456 } });
    await sleep(1400);
    const p = on(w, d);
    check("device from before the rule: the note is there at load", shown(p.keyNote()) && p.key().value === "");
    check("device from before the rule: the page stages nothing by itself", w.eval("store").count() === 0);
    p.type("tx_power_dbm", "3"); await sleep(100);
    const put = await p.save();
    check("device from before the rule: a save of another field is refused with the device's words",
      put === null && w.__mockState.bleKeyRefused === 1 && DEVICE_WORDS.test(p.page()), { put, refused: w.__mockState.bleKeyRefused });
    p.flip("enabled", false); await sleep(150);
    check("device from before the rule: Bluetooth switched off hides the note", !shown(p.keyNote()));
    check("device from before the rule: no page errors", errs.length === 0, errs.slice(0, 2));
    w.close();
  }

  /* ---- 4. the pairing guard ---- */
  {
    const { w, d } = load({ ble: { enabled: true, passkey: 482917 } }, { pair_failed: 2, pair_wait_s: 0 });
    await sleep(1400);
    const p = on(w, d);
    check("two failed pairings: no note yet (the first two cost nothing)", !shown(p.guardNote()));
    w.close();
  }
  {
    const { w, d, errs } = load({ ble: { enabled: true, passkey: 482917 } }, { pair_failed: 3, pair_wait_s: 912 });
    await sleep(1400);
    const p = on(w, d);
    const g = p.guardNote();
    check("three failed pairings: the note is there, a warning, behind the passkey note",
      shown(g) && g.classList.contains("warn") && g.previousElementSibling === p.keyNote() && !shown(p.keyNote()));
    check("three failed pairings: it says how many, how long, and that a paired phone is not kept out",
      /^3 pairing attempts in a row have failed/.test(g.textContent.trim()) && /listens to a new pairing again in 15 min\./.test(g.textContent) &&
      /A phone that is already paired connects as before\./.test(g.textContent), g.textContent.slice(0, 160));
    check("three failed pairings: Allow pairing now, on the right",
      !!p.act("ble-pair-reset") && /^Allow pairing now$/.test(p.act("ble-pair-reset").textContent.trim()) &&
      /flex-end/.test(p.act("ble-pair-reset").parentElement.getAttribute("style") || ""));
    p.advBtn().click(); await sleep(150);
    check("three failed pairings: Show advanced does not take the note away", shown(p.guardNote()));
    p.act("ble-pair-reset").click(); await sleep(400);
    check("Allow pairing now: one POST to /api/ble/pairing/reset", w.__mockState.blePairResets === 1, w.__mockState.blePairResets);
    check("Allow pairing now: the note is gone and the page says so", !shown(p.guardNote()) && /A new phone can pair now/.test(p.page()));
    check("Allow pairing now: no setting is staged by it", w.eval("store").count() === 0);
    check("pairing guard: no page errors", errs.length === 0, errs.slice(0, 2));
    w.close();
  }
  {
    const { w, d } = load({ ble: { enabled: true, passkey: 482917 } }, { pair_failed: 9, pair_wait_s: 86400 });
    await sleep(1400);
    const p = on(w, d);
    check("nine failed pairings, a day to wait: the wait reads in hours",
      shown(p.guardNote()) && /^9 pairing attempts/.test(p.guardNote().textContent.trim()) && /again in 24 h\./.test(p.guardNote().textContent), p.guardNote().textContent.slice(0, 160));
    w.close();
  }
  {
    const { w, d } = load({ ble: { enabled: true, passkey: 482917 } }, { pair_failed: 4, pair_wait_s: 45 });
    await sleep(1400);
    const p = on(w, d);
    check("a short wait reads in seconds", shown(p.guardNote()) && /again in 45 s\./.test(p.guardNote().textContent), p.guardNote().textContent.slice(0, 160));
    w.close();
  }
  {
    const { w, d } = load({ ble: { enabled: true, passkey: 482917 } }, { pair_failed: 3, pair_wait_s: 0 });
    await sleep(1400);
    const p = on(w, d);
    check("the wait is over: the note stays without a wait and without the button",
      shown(p.guardNote()) && !/listens to a new pairing again/.test(p.guardNote().textContent) && !p.act("ble-pair-reset"), p.guardNote().textContent.slice(0, 160));
    w.close();
  }
  {
    const { w, d } = load({ ble: { enabled: false } }, { pair_failed: 5, pair_wait_s: 900 });
    await sleep(1400);
    const p = on(w, d);
    check("Bluetooth off: no pairing note", !shown(p.guardNote()));
    w.close();
  }

  console.log(fails ? `BLE KEY PROBE FAIL (${fails})` : "BLE KEY PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
