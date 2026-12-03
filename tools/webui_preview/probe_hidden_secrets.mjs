/* Probe (2026-12-03): the secrets the device no longer returns, on the page. The
   Bluetooth passkey (a number, served as null), the SIM PIN and the two webhook
   addresses (served as "") read as "unchanged, type to replace" instead of looking
   empty; a save that does not touch them sends back what was served, so the device
   keeps its own; a typed value replaces it; Remove leaves the key out of the save,
   which is how a stored SIM PIN or address is taken away now that a blank keeps it.
   Runs over the mock API, which hides and keeps these keys the way the device does.
   Prints HIDDEN SECRETS PROBE PASS. */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const KEEP = /unchanged, type to replace/;

function load(hash, preset) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/" + hash,
    pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = preset;
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
      if (!w.TextEncoder) { w.TextEncoder = TextEncoder; w.TextDecoder = TextDecoder; }
    },
  });
  return { w: dom.window, d: () => dom.window.document, errs };
}

/* the helpers of one loaded page */
function on(w, d) {
  const $ = (sel) => d().querySelector(sel);
  const row = (k) => $('#view .frow[data-key="' + k + '"]');
  const input = (k) => row(k) && row(k).querySelector("input");
  const button = (k, re) => row(k) && [...row(k).querySelectorAll("button")].find((b) => re.test(b.textContent));
  const fire = (el, type) => el.dispatchEvent(new w.Event(type, { bubbles: true }));
  const type = (k, v) => { const el = input(k); el.value = v; fire(el, "input"); fire(el, "change"); };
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
  return { $, row, input, button, type, nav, save, stored: (c) => w.__mockSettings[c].values, text: () => $("#view").textContent };
}

(async () => {
  /* ---- the Bluetooth passkey: a number, served as null ---- */
  {
    const { w, d, errs } = load("#/settings/bluetooth", { ble: { enabled: true, passkey: 482917 } });
    await sleep(1400);
    const p = on(w, d);
    const pk = p.input("passkey");
    check("passkey: the field is there, empty, and says unchanged", !!pk && pk.value === "" && KEEP.test(pk.placeholder), pk && { value: pk.value, placeholder: pk.placeholder });
    check("passkey: the stored number is nowhere on the page", !/482917/.test(d().documentElement.outerHTML.replace(/<script[\s\S]*?<\/script>/g, "")));
    /* another key of the card changes, the passkey is not touched */
    p.type("tx_power_dbm", "3"); await sleep(60);
    let put = await p.save();
    check("passkey: a save that does not touch it sends null back", !!put && put.component === "ble_manager" && "passkey" in put.body && put.body.passkey === null, put && put.body.passkey);
    check("passkey: the device keeps its own", p.stored("ble_manager").passkey === 482917, p.stored("ble_manager").passkey);

    await p.nav("#/power"); await p.nav("#/settings/bluetooth");
    p.type("passkey", "271828"); await sleep(60);
    put = await p.save();
    check("passkey: a typed one is sent as a number and stored", !!put && put.body.passkey === 271828 && p.stored("ble_manager").passkey === 271828, put && put.body.passkey);

    await p.nav("#/power"); await p.nav("#/settings/bluetooth");
    p.type("passkey", "5"); await sleep(40); p.type("passkey", ""); await sleep(60);
    put = await p.save();
    check("passkey: typed and blanked again is null (keep), never 0 (the passkey 000000)", !!put && put.body.passkey === null && p.stored("ble_manager").passkey === 271828, put && put.body.passkey);
    check("passkey: no page errors", errs.length === 0, errs.slice(0, 2));
  }

  /* ---- the SIM PIN: served as "", removable ---- */
  {
    const { w, d, errs } = load("#/usb/settings", {});
    await sleep(1400);
    const p = on(w, d);
    Object.assign(p.stored("espnetlink"), { enabled: true, sim_pin: "4321" });
    await p.nav("#/power"); await p.nav("#/usb/settings");
    const pin = p.input("sim_pin");
    check("SIM PIN: a masked field, empty, that says unchanged", !!pin && pin.type === "password" && pin.value === "" && KEEP.test(pin.placeholder), pin && { type: pin.type, value: pin.value, placeholder: pin.placeholder });
    check("SIM PIN: it has Show and Remove", !!p.button("sim_pin", /^show$/) && !!p.button("sim_pin", /^Remove$/));
    check("SIM PIN: the help says a blank keeps it and Remove means no PIN", /leave it blank to keep it/i.test(p.row("sim_pin").textContent) && /Remove for no PIN/.test(p.row("sim_pin").textContent));
    check("SIM PIN: the stored PIN is not in a field of the page", ![...d().querySelectorAll("#view input")].some((i) => i.value === "4321"));

    p.type("apn", "internet"); await sleep(60);
    let put = await p.save();
    check("SIM PIN: a save that does not touch it sends \"\" back", !!put && put.component === "espnetlink" && put.body.sim_pin === "" && put.body.apn === "internet", put && put.body.sim_pin);
    check("SIM PIN: the device keeps its own", p.stored("espnetlink").sim_pin === "4321", p.stored("espnetlink").sim_pin);

    await p.nav("#/power"); await p.nav("#/usb/settings");
    p.button("sim_pin", /^Remove$/).click(); await sleep(60);
    check("SIM PIN: after Remove the field says it will be removed", /Will be removed when saved/.test(p.input("sim_pin").placeholder) && p.input("sim_pin").value === "");
    put = await p.save();
    check("SIM PIN: Remove leaves the key out of the save", !!put && put.component === "espnetlink" && !("sim_pin" in put.body), put && Object.keys(put.body));
    check("SIM PIN: the device holds none after it", p.stored("espnetlink").sim_pin === "", p.stored("espnetlink").sim_pin);

    await p.nav("#/power"); await p.nav("#/usb/settings");
    p.button("sim_pin", /^Remove$/).click(); await sleep(40);
    p.type("sim_pin", "9876"); await sleep(60);
    check("SIM PIN: typing after Remove takes the Remove back", KEEP.test(p.input("sim_pin").placeholder));
    put = await p.save();
    check("SIM PIN: a typed PIN is sent and stored", !!put && put.body.sim_pin === "9876" && p.stored("espnetlink").sim_pin === "9876", put && put.body.sim_pin);
    check("SIM PIN: no page errors", errs.length === 0, errs.slice(0, 2));
  }

  /* ---- the webhook addresses: served as "", typed in clear, removable ---- */
  {
    const { w, d, errs } = load("#/automate/homeassistant", {});
    await sleep(1600);
    const p = on(w, d);
    const first = p.stored("ha_webhooks").url;
    Object.assign(p.stored("ha_webhooks"), { url2: "https://away.example/api/webhook/8f4a21be" });
    await p.nav("#/power"); await p.nav("#/automate/homeassistant");
    const u = p.input("url"), u2 = p.input("url2");
    check("webhook: both address fields are empty text fields that say unchanged",
      !!u && !!u2 && u.type === "text" && u2.type === "text" && u.value === "" && u2.value === "" && KEEP.test(u.placeholder) && KEEP.test(u2.placeholder),
      u && { type: u.type, value: u.value, placeholder: u.placeholder });
    check("webhook: each has Remove and no Show", !!p.button("url", /^Remove$/) && !!p.button("url2", /^Remove$/) && !p.button("url", /^show$/));

    p.type("interval_s", "30"); await sleep(60);
    let put = await p.save();
    check("webhook: a save that does not touch them sends \"\" back for both", !!put && put.component === "ha_webhooks" && put.body.url === "" && put.body.url2 === "", put && [put.body.url, put.body.url2]);
    check("webhook: the device keeps both addresses", p.stored("ha_webhooks").url === first && /away\.example/.test(p.stored("ha_webhooks").url2), [p.stored("ha_webhooks").url, p.stored("ha_webhooks").url2]);

    await p.nav("#/power"); await p.nav("#/automate/homeassistant");
    p.button("url2", /^Remove$/).click(); await sleep(60);
    put = await p.save();
    check("webhook: Remove on the failover leaves it out and keeps the first", !!put && !("url2" in put.body) && put.body.url === "" && p.stored("ha_webhooks").url2 === "" && p.stored("ha_webhooks").url === first,
      put && Object.keys(put.body).filter((k) => /^url/.test(k)));

    await p.nav("#/power"); await p.nav("#/automate/homeassistant");
    p.type("url", "http://ha.lan:8123/api/webhook/new1"); await sleep(60);
    put = await p.save();
    check("webhook: a typed address replaces the stored one", !!put && put.body.url === "http://ha.lan:8123/api/webhook/new1" && p.stored("ha_webhooks").url === "http://ha.lan:8123/api/webhook/new1", put && put.body.url);
    check("webhook: no page errors", errs.length === 0, errs.slice(0, 2));
  }

  console.log(fails ? `HIDDEN SECRETS PROBE FAIL (${fails})` : "HIDDEN SECRETS PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
