/* Probe (2026-10-01): the Quick Setup wizard (web/setup.js chunk) over the
   mock API. Two page boots: a FRESH device (factory AP password) that must
   land on the wizard and be walked end to end (safety, use case, MQTT
   details, AP password, WiFi scan with an open network, review, the single
   submit, the deep link into the checks, the vehicle scan phases, finish),
   and a CONFIGURED device that must boot on Status, keep the sidebar entry
   and honour "Skip setup for now".
   usage: node probe_setup.mjs   (npm i jsdom first; node >= 20) */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra !== undefined ? "  [" + JSON.stringify(extra) + "]" : "")); if (!ok) { fails++; process.exitCode = 1; } };

function boot(url, preset) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message + " " + (e.detail && e.detail.stack || "").slice(0, 300)));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url, pretendToBeVisual: true, virtualConsole: vc,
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
  const $ = (sel) => d().querySelector(sel), $$ = (sel) => [...d().querySelectorAll(sel)];
  const fire = (el, type) => el.dispatchEvent(new w.Event(type, { bubbles: true }));
  const setText = (el, v) => { el.value = v; fire(el, "input"); fire(el, "change"); };
  const tick = (el, on) => { el.checked = on !== false; fire(el, "change"); };
  const btn = (re) => $$("#view button").find((b) => re.test(b.textContent.trim()));
  const h2 = () => (($("#view h2") || {}).textContent || "").trim();
  const text = () => ($("#view") || {}).textContent || "";
  const nav = (hash) => { w.location.hash = hash; w.dispatchEvent(new w.Event("hashchange")); };
  const modalBtn = (re) => [...d().querySelectorAll("#modal-root .acts button")].find((b) => re.test(b.textContent));
  const modalText = () => ($("#modal-root") || {}).textContent || "";
  return { w, d, $, $$, fire, setText, tick, btn, h2, text, nav, errs, modalBtn, modalText, M: () => w.__mockState, S: () => w.__MOCK_SETTINGS__ };
}

(async () => {
  /* ---------------- fresh device ---------------- */
  {
    /* an ESPNetLink on the connector of the fresh device (2026-10-07: the USB step) */
    const p = boot("http://wican.local/", { apDefaultPassword: true, usb: "espnetlink_fresh" });
    await sleep(1500);
    check("fresh device: the default route opens the wizard", p.w.location.hash === "#/setup" || p.w.location.hash.startsWith("#/setup/") || /Quick Setup/.test((p.$("#view h1") || {}).textContent || ""), p.w.location.hash);
    check("focused layout: #app carries setup-focus", p.$("#app").classList.contains("setup-focus"));
    check("rail lists thirteen steps (USB devices since 2026-10-07)", p.$$(".qs-step").length === 13 && /USB devices/.test(p.$('.qs-step[data-step="usb"]').textContent), p.$$(".qs-step").length);
    check("safety screen first", /Keep your WiCAN private/.test(p.h2()), p.h2());
    let cont = p.btn(/^Continue$/);
    check("Continue disabled until the three rules are ticked", cont && cont.disabled);
    p.$$(".qs-agree input[type=checkbox]").forEach((c) => p.tick(c));
    cont = p.btn(/^Continue$/);
    check("Continue enabled after ticking", cont && !cont.disabled);
    cont.click(); await sleep(250);
    check("use case screen", /How will you use WiCAN/.test(p.h2()), p.h2());
    check("Home Assistant preselected", p.$('.qs-tile[data-use="ha"]').classList.contains("sel"));
    /* WiFi only is a tile (Ali, 2026-10-07): chosen, the use-case screen leaves the rail and the
       steps renumber */
    check("a third tile: Just connect WiCAN to my WiFi", !!p.$('.qs-tile[data-use="wifi"]') && /Just connect WiCAN to my WiFi/.test(p.$('.qs-tile[data-use="wifi"]').textContent) && !p.$("#qs-use-wifi"));
    p.$('.qs-tile[data-use="wifi"]').click(); await sleep(250);
    check("WiFi only chosen: no Home Assistant step on the rail, Access point is step 3", !p.$('.qs-step[data-step="details"]') && /^3/.test(p.$('.qs-step[data-step="ap"] .n').textContent) && p.$$(".qs-step").length === 12, [p.$$(".qs-step").length, (p.$('.qs-step[data-step="ap"] .n') || {}).textContent]);
    p.$('.qs-tile[data-use="mqtt"]').click(); await sleep(250);
    check("MQTT chosen again: the step is back, thirteen on the rail", !!p.$('.qs-step[data-step="details"]') && p.$$(".qs-step").length === 13);
    check("MQTT tile selects and the rail label follows", p.$('.qs-tile[data-use="mqtt"]').classList.contains("sel") && /MQTT broker/.test(p.$('.qs-step[data-step="details"]').textContent));
    p.btn(/^Continue$/).click(); await sleep(400);
    check("MQTT details screen", /Your MQTT broker/.test(p.h2()), p.h2());
    cont = p.btn(/^Continue$/);
    check("Continue waits for a broker address", cont && cont.disabled === !p.$("#qs-mq-url").value);
    p.setText(p.$("#qs-mq-url"), "mqtt://10.0.0.5:1883");
    p.setText(p.$("#qs-mq-user"), "wican");
    p.setText(p.$("#qs-mq-pw"), "secret12");
    p.setText(p.$("#qs-mq-period"), "7");
    cont = p.btn(/^Continue$/);
    check("Continue enabled with an address", cont && !cont.disabled);
    cont.click(); await sleep(300);
    check("AP password screen with the factory warning", /Secure the access point/.test(p.h2()) && /factory password/.test(p.text()), p.h2());
    cont = p.btn(/^Continue$/);
    check("Continue disabled with no password", cont && cont.disabled);
    p.setText(p.$("#qs-ap-pw"), "@meatpi#"); p.setText(p.$("#qs-ap-pw2"), "@meatpi#");
    check("the factory password is refused", p.btn(/^Continue$/).disabled && /That is the factory password/.test(p.text()));
    p.setText(p.$("#qs-ap-pw"), "garage-door-2026"); p.setText(p.$("#qs-ap-pw2"), "garage-door-2025");
    check("mismatch keeps Continue disabled", p.btn(/^Continue$/).disabled && /two passwords differ/.test(p.text()));
    p.setText(p.$("#qs-ap-pw2"), "garage-door-2026");
    check("matching password enables Continue", !p.btn(/^Continue$/).disabled);
    p.btn(/^Continue$/).click(); await sleep(600);
    check("WiFi screen with the scan list", /Join your home WiFi/.test(p.h2()) && p.$$(".qs-net").length >= 3, p.$$(".qs-net").length);
    check("duplicate names collapse to one row (strongest)", p.$$('.qs-net[data-ssid="HomeWiFi"]').length === 1);
    check("security comes from auth_mode (Neighbor is WPA2/3, CafeFree open)", /WPA2\/3/.test(p.$('.qs-net[data-ssid="Neighbor"]').textContent) && /Open/.test(p.$('.qs-net[data-ssid="CafeFree"]').textContent));
    p.$('.qs-net[data-ssid="CafeFree"]').click(); await sleep(50);
    check("an open network blocks Continue with a warning", p.btn(/Test and continue|^Continue$/).disabled && /has no password/.test(p.text()));
    p.$('.qs-net[data-ssid="Neighbor"]').click(); await sleep(50);
    check("a protected network needs a password first", p.btn(/Test and continue/).disabled);
    p.setText(p.$("#qs-wifi-pw"), "letmein-please");
    check("password enables Test and continue (2026-10-06: the connection test runs before Review)", !p.btn(/Test and continue/).disabled);
    /* after it joins (Ali, 2026-10-07): Station only is the default on a fresh device; Access
       point + Station reveals the auto-off box, ticked by default */
    check("after it joins: Station only is the default, no auto-off box yet", /After it joins/.test(p.text()) && p.$("#qs-mode-sta") && p.$("#qs-mode-sta").checked && !p.$("#qs-mode-apsta").checked && !p.$("#qs-ap-auto") && /hold its button for 5 seconds/.test(p.text()));
    p.$("#qs-mode-apsta").click(); p.fire(p.$("#qs-mode-apsta"), "change"); await sleep(100);
    check("Access point + Station reveals the auto-off box, ticked by default", p.$("#qs-mode-apsta").checked && !!p.$("#qs-ap-auto") && p.$("#qs-ap-auto").checked && /Turn the access point off while WiCAN is on Neighbor/.test(p.text()));
    p.$("#qs-mode-sta").click(); p.fire(p.$("#qs-mode-sta"), "change"); await sleep(100);
    check("back to Station only: the box is gone", p.$("#qs-mode-sta").checked && !p.$("#qs-ap-auto"));
    const auto0 = p.S().wifi_manager.values.ap_auto_disable;
    p.btn(/Test and continue/).click(); await sleep(400);
    check("the test starts: POST /api/wifi/try, the Trying card, the button says Testing", p.M().tryPosts === 1 && /Trying Neighbor/.test(p.text()) && /nothing is saved/.test(p.text()) && /Testing/.test((p.$(".qs-foot button.pri") || {}).textContent || ""), [p.M().tryPosts, (p.$(".qs-foot button.pri") || {}).textContent]);
    await sleep(2800);
    /* the USB step (Ali, 2026-10-07: "quick setup for usb devices such as espnetlink, usb to
       ethernet and gps"): the connector read live, the dongle found with its basics read over
       the cable, USB Ethernet recommended, the carrier settings optional */
    check("the network accepted the password: on to the USB step", /What is on the USB connector/.test(p.h2()), p.h2());
    check("USB step: three tiles, the ESPNetLink lit with Found, the others dim", p.$$(".qs-tile").length === 3 && p.$('.qs-tile[data-usb="espnetlink"]').classList.contains("sel") && /Found/.test(p.$('.qs-tile[data-usb="espnetlink"]').textContent) && p.$('.qs-tile[data-usb="eth"]').classList.contains("later") && p.$('.qs-tile[data-usb="gps"]').classList.contains("later"));
    check("USB step: a fresh device says the dongle pairs after the restart and restarts once more", /ESPNetLink found, pairs after the restart/.test(p.text()) && /restarts once more/.test(p.text()) && /firmware v1\.22-41/.test(p.text()));
    check("USB step: the basics read over the cable: SIM found, the carrier and type, the signal with a word, internet with the address, GPS no fix", /SIM/.test(p.text()) && /Found/.test(p.text()) && /ALDI Mobile \(eMTC\)/.test(p.text()) && /-67 dBm, fair/.test(p.text()) && /10\.86\.12\.44/.test(p.text()) && /No fix yet/.test(p.text()), (p.text().match(/SIM[\s\S]{0,160}/) || [])[0]);
    check("USB step: USB Ethernet is recommended and ticked, the GPS note names WiFi modem as the way out", p.$("#qs-nl-usb") && p.$("#qs-nl-usb").checked && !p.$("#qs-nl-wifi").checked && /USB Ethernet \(recommended\)/.test(p.text()) && /never gets a fix this way/.test(p.text()) && /switch to WiFi modem/.test(p.text()));
    /* 2026-10-28: the APN is asked on its own (a Simbase SIM on the dongle's default APN never
       attached while the field sat folded under "optional"): the provider note, the live verdict
       from the dongle's health (online on the default here), username and password folded */
    check("USB step: the APN is asked on its own with the provider note and the live verdict, username and password folded", !!p.$("#qs-apn") && !p.$("#qs-apn").closest("details") && /Your SIM's APN/.test(p.text()) && /SIM provider/.test(p.text()) && !!p.$("#qs-apn-verdict") && /Online/.test(p.$("#qs-apn-verdict").textContent) && /default APN/.test(p.$("#qs-apn-verdict").textContent) && !!p.$("#qs-apn-user") && !!p.$("#qs-apn-pw") && !!p.$("#qs-apn-user").closest("details") && !p.$("#qs-apn-user").closest("details").open, (p.$("#qs-apn-verdict") || {}).textContent);
    p.setText(p.$("#qs-apn"), "telstra.internet");
    p.btn(/^Continue$/).click(); await sleep(400);
    check("Review with the verdict after the USB step", /Review, then restart/.test(p.h2()) && /Password accepted/.test(p.text()) && /10\.42\.0\.62/.test(p.text()), p.h2());
    /* Review is a checklist (Ali's sketch, 2026-10-07): a circle per row, the title in its
       column, the value and details beside it; three settled, the USB connector and the vehicle
       data pending; no pills */
    check("review: a checklist of five rows, three done circles and two pending, no pills", p.$$(".qs-rv li").length === 5 && p.$$(".qs-rv .ci").length === 5 && p.$$(".qs-rv .ci.pend").length === 2 && p.$$(".qs-rv .ci.warn").length === 0 && p.$$(".qs-rv .chip").length === 0, { rows: p.$$(".qs-rv li").length, pend: p.$$(".qs-rv .ci.pend").length });
    check("review: the USB connector row names the dongle, USB Ethernet, the APN and what the restart does", /USB connector/.test(p.text()) && /ESPNetLink/.test(p.text()) && /USB Ethernet/.test(p.text()) && /APN telstra\.internet/.test(p.text()) && /Pairs after the restart/.test(p.text()) && /Carrier settings sent to the dongle/.test(p.text()), (p.text().match(/USB connector[\s\S]{0,200}/) || [])[0]);
    check("Review: step 3 is the address itself, Station only on the rows (the access point off after the restart, the button named)", /open http:\/\/10\.42\.0\.62\/#\/setup\/checks/.test(p.text()) && /Station only/.test(p.text()) && /Off after the restart/.test(p.text()) && /hold the button 5 s/.test(p.text()) && /drops off WiCAN_[0-9a-f]+ for good/.test(p.text()) && !/\.local/.test(p.text()), (p.text().match(/Connect your phone[^.]*/) || [])[0]);
    check("review screen summarises everything", /Review, then restart/.test(p.h2()) && /Neighbor/.test(p.text()) && /mqtt:\/\/10\.0\.0\.5:1883/.test(p.text()) && /New password/.test(p.text()), p.h2());
    const puts0 = p.M().puts || 0;
    p.btn(/Save and restart/).click(); await sleep(900);
    const wf = p.S().wifi_manager.values, mq = p.S().mqtt_manager.values, dd = p.S().data_destinations.values;
    check("one submit: wifi_manager PUT carries mode sta (the default) + station + trusted + new AP password, ap_auto_disable untouched", wf.mode === "sta" && wf.ap_auto_disable === auto0 && wf.sta_ssid === "Neighbor" && wf.sta_password === "letmein-please" && wf.sta_trusted === true && wf.ap_password === "garage-door-2026", { mode: wf.mode, auto: [wf.ap_auto_disable, auto0], ssid: wf.sta_ssid, trusted: wf.sta_trusted });
    check("mqtt_manager PUT enables the broker", mq.enabled === true && mq.url === "mqtt://10.0.0.5:1883" && mq.username === "wican" && mq.broker_password === "secret12", { enabled: mq.enabled, url: mq.url });
    const row = (dd.destinations || []).find((x) => x.type === "mqtt" && x.url === "~/autopid");
    check("data_destinations PUT has the ~/autopid mqtt row at the chosen period", dd.enabled === true && row && row.enabled === true && row.period_s === 7, row && { period: row.period_s, enabled: row.enabled });
    const nl = p.S().espnetlink.values;
    check("espnetlink PUT carries the recommended mode (usb_rndis) and the APN, the rest untouched", nl.mode === "usb_rndis" && nl.enabled === true && nl.apn === "telstra.internet" && nl.apn_user === "" && nl.auto_pair === true, { mode: nl.mode, apn: nl.apn });
    check("four PUTs went out (the USB step's espnetlink one included)", (p.M().puts || 0) - puts0 === 4, (p.M().puts || 0) - puts0);
    check("reconnect screen with the address link carrying the resume hash and the use case (mqtt), no mDNS name", /Now switch networks/.test(p.h2()) && (p.$(".qs-link .url") || {}).textContent === "http://10.42.0.62/#/setup/checks/mqtt" && !/\.local/.test(p.text()), (p.$(".qs-link .url") || {}).textContent);
    check("reconnect screen, Station only: the fallback names the router's device list and the button, with the access point address", /router's device list/.test(p.text()) && /hold WiCAN's button for 5 seconds/.test(p.text()) && /192\.168\.80\.1\/#\/setup\/checks|192\.168\.0\.10\/#\/setup\/checks/.test(p.text()));

    /* the phone comes back on the home network: deep link into the checks */
    p.M().apDefaultPassword = false;
    p.M().usb = "espnetlink";   /* after the restart the dongle paired and is in use over the cable */
    await p.w.ping();
    p.nav("#/setup/checks/mqtt"); await sleep(700);
    check("deep link (with the use case segment) lands on the checks screen", /Connected through/.test(p.h2()), p.h2());
    const cards = p.$$(".qs-check");
    check("WiFi, access point (off: Station only), ESPNetLink and MQTT cards are shown, no mDNS name", cards.length === 4 && /joined/.test(cards[0].textContent) && /router's device list shows it as wican_/.test(cards[0].textContent) && /Access point off: Station only/.test(cards[1].textContent) && /hold its button for 5 seconds/i.test(cards[1].textContent) && /ESPNetLink (paired|connected)/.test(cards[2].textContent) && /MQTT broker connected/.test(cards[3].textContent) && !/\.local/.test(p.text()), cards.map((c) => c.querySelector("b").textContent));
    check("checks: the dongle card reads the device (no step state at the new address): in use over the cable, the rows in the same box", !!p.$(".qs-nlcard") && /In use/.test(p.$(".qs-nlcard").textContent) && /over the cable/.test(p.$(".qs-nlcard").textContent) && /-59 dBm, good/.test(p.$(".qs-nlcard").textContent) && /9 satellites/.test(p.$(".qs-nlcard").textContent), (p.$(".qs-nlcard") || {}).textContent);
    check("rail: the seven steps before the restart show as done", p.$$(".qs-step.done").length === 8, p.$$(".qs-step.done").length);
    /* a FRESH device: polling off, the firmware's 1 s default group (the mock ships autopid on) */
    p.S().autopid.values.enabled = false;
    p.btn(/Set up my vehicle/).click(); await sleep(600);
    check("vehicle screen", /Your vehicle/.test(p.h2()), p.h2());
    let det = p.btn(/Detect my vehicle/);
    check("detect waits for the plug + ignition acknowledgements", det && det.disabled);
    p.tick(p.$("#qs-plugged")); p.tick(p.$("#qs-ignition"));
    det = p.btn(/Detect my vehicle/);
    check("detect enabled after both ticks", det && !det.disabled);
    det.click(); await sleep(400);
    check("detection shows the protocol phase first", /Detecting the OBD protocol/.test(p.text()) && p.$(".qs-spin") !== null);
    await sleep(1500);
    check("then the VIN phase, protocol done", /Reading the VIN/.test(p.text()) && /Done/.test(p.text()));
    await sleep(2600);
    check("result: new vehicle, VIN, detected protocol, PID count, no pills (2026-10-07)", /New vehicle/.test(p.text()) && /1WCAN0FW0P0000001/.test(p.text()) && /CAN 11-bit 500 kbit\/s/.test(p.text()) && /8 answered/.test(p.text()) && /none chosen yet/.test(p.text()) && p.$$(".qs-kv .chip").length === 0, p.text().slice(0, 200));
    /* 2. Standard PIDs: the scan found what the car answers, the user chooses what WiCAN reads
       (Ali, 2026-10-07): nothing chosen for a new car, the page's picker (the Automate one) */
    check("section 3 is the standard PID choice, the profile section 4 (section 1 is the car, 2026-10-26), nothing chosen yet", /3\. Standard PIDs/.test(p.text()) && /4\. Vehicle profile/.test(p.text()) && /None chosen yet/.test(p.text()) && !!p.btn(/Choose PIDs/), p.text().match(/\d\. [A-Z][a-z]+ [a-zP]+/g));
    p.btn(/Choose PIDs/).click(); await sleep(300);
    const pickBoxes = () => [...p.$$('#modal-root input[type="checkbox"]')];
    check("the picker lists the 8 PIDs the scan found, none ticked, Add selected", /Standard PIDs this car answers/.test(p.modalText()) && pickBoxes().length === 8 && pickBoxes().every((b) => !b.checked) && !!p.modalBtn(/Add selected/) && /0 ticked/.test(p.modalText()), { boxes: pickBoxes().length });
    for (const b of pickBoxes()) { const row = b.closest("label"); if (/010C1|010D1|01051|012F1/.test(row.textContent)) { b.click(); p.fire(b, "change"); } }
    check("four ticked, the count follows", /4 ticked/.test(p.modalText()));
    p.modalBtn(/Add selected/).click(); await sleep(300);
    check("the choice shows on the step: 4 of 8, named, with Change; the card says 4 chosen", /4 of 8 chosen: /.test(p.text()) && /Fuel Level/.test(p.text()) && !!p.btn(/^Change$/) && /4 chosen/.test(p.text()), p.text().match(/4 of 8 chosen[^.]*/) && p.text().match(/4 of 8 chosen[^.]*/)[0]);
    check("the store lists the car as current, profile pending", /Vehicles this WiCAN knows/.test(p.text()) && /Profile pending|Current/.test(p.text()));
    check("a name field is offered", !!p.$("#qs-veh-name"));
    check("profile radios offer another profile and none", !!p.$("#qs-prof-other") && !!p.$("#qs-prof-none"));
    let fin = p.btn(/^Continue$/);
    check("Continue waits for a profile choice", fin && fin.disabled);
    let tb = p.btn(/Test profile/);
    check("Test profile disabled without a chosen profile", tb && tb.disabled);
    p.$("#qs-prof-none").click(); p.fire(p.$("#qs-prof-none"), "change"); await sleep(200);
    fin = p.btn(/^Continue$/);
    check("standard PIDs only enables Continue", fin && !fin.disabled);
    /* a profile through the shared picker (the mock serves the published list) */
    p.$("#qs-prof-other").click(); p.fire(p.$("#qs-prof-other"), "change"); await sleep(900);
    const mk = p.$("#modal-root .vp-make");
    check("Another profile opens the picker with makes", !!mk);
    if (mk) { mk.click(); await sleep(150); const row = p.$("#modal-root .vp-row"); if (row) row.click(); await sleep(150); const use = p.modalBtn(/Use this profile/); if (use) use.click(); await sleep(400); }
    check("the picked profile shows next to Another profile", !!p.$(".qs-radios .sel"), (p.$(".qs-radios .sel") || {}).textContent);
    tb = p.btn(/Test profile/);
    check("Test profile enabled with a chosen profile", tb && !tb.disabled);
    tb.click(); await sleep(1800);
    check("the test popup lists parameters with values and a summary", /^Test: /.test(((p.$("#modal-root h3") || {}).textContent || "")) && p.$$("#modal-root tbody tr").length > 0 && /parameters answered/.test(p.modalText()), { rows: p.$$("#modal-root tbody tr").length });
    p.modalBtn(/Use this profile/).click(); await sleep(300);
    p.setText(p.$("#qs-veh-name"), "Bench car");
    const pids0 = p.M().autopidCfg.pids.filter((x) => x.type === "specific").length;
    check("vehicle step ends with Continue (Finish moved to the reading rules)", !!p.btn(/^Continue$/) && !p.btn(/Finish and restart/));
    p.btn(/^Continue$/).click(); await sleep(1600);
    /* ---- the Battery and sleep step (2026-10-01): the probe plays the car through the mock battery ---- */
    check("battery step after the vehicle", /When should WiCAN sleep/.test(p.h2()), p.h2());
    check("rail has thirteen steps", p.$$(".qs-step").length === 13, p.$$(".qs-step").length);
    check("the live reading shows ONE decimal", /^12\.5V$/.test((p.$("#qs-pwr-big") || {}).textContent || ""), (p.$("#qs-pwr-big") || {}).textContent);
    check("waiting for the engine, Continue locked", /Waiting for the engine/.test(p.text()) && p.$("#qs-pwr-continue") && p.$("#qs-pwr-continue").disabled);
    check("the skip is a real button quoting the device pair with one decimal (Ali, 2026-10-06)", !!p.$("#qs-pwr-keep") && /Skip, keep the defaults \(13\.1 \/ 13\.2 V\)/.test(p.$("#qs-pwr-keep").textContent) && !p.$("#qs-pwr-keep").classList.contains("gh") && !p.$("#qs-pwr-keep").disabled, (p.$("#qs-pwr-keep") || {}).textContent);
    p.M().batteryV = 14.31; await sleep(7600);
    check("charging captured by itself from six stable readings, one decimal", /14\.3 V charging/.test(p.text()) && !/14\.31/.test(p.text()), (p.text().match(/1\d\.\d+ V charging/) || [])[0]);
    check("the engine-off row is now the active one", /Waiting for the engine to stop/.test(p.text()));
    p.M().batteryV = 12.78; await sleep(13500);
    check("the drop was noticed and the rest captured, one decimal", /12\.8 V resting/.test(p.text()), (p.text().match(/1\d\.\d+ V resting/) || [])[0]);
    check("recommended pair from the two readings: sleep 13.1, wake 13.3", (p.$("#qs-pwr-sleep-val") || {}).textContent === "13.1 V" && (p.$("#qs-pwr-wake-val") || {}).textContent === "13.3 V", { s: (p.$("#qs-pwr-sleep-val") || {}).textContent, w: (p.$("#qs-pwr-wake-val") || {}).textContent });
    check("the trace carries both threshold lines", p.$$("#qs-pwr-trace line.t").length === 2 && /sleep 13\.1 V/.test(p.$("#qs-pwr-trace").textContent) && /wake 13\.3 V/.test(p.$("#qs-pwr-trace").textContent));
    check("the summary names the margins with one decimal", /below 13\.1 V for 5 minutes/.test(p.text()) && /above 13\.3 V/.test(p.text()) && /0\.3 V above resting, 1\.0 V below charging/.test(p.text()), (p.text().match(/Margins on your car[^.]*\./) || [])[0]);
    check("Continue unlocked once both readings are in", p.$("#qs-pwr-continue") && !p.$("#qs-pwr-continue").disabled);
    check("the wake row quotes the device's wake-up delay", /Above this voltage for 0\.5 s/.test(p.text()));
    const sl = p.$("#qs-pwr-sleep"); sl.value = "13.3"; p.fire(sl, "input"); await sleep(150);
    check("dragging sleep up pushes wake to keep the 0.1 V band", (p.$("#qs-pwr-wake-val") || {}).textContent === "13.4 V" && !!p.btn(/Back to the recommendation/), (p.$("#qs-pwr-wake-val") || {}).textContent);
    const wk = p.$("#qs-pwr-wake"); wk.value = "14.3"; p.fire(wk, "input"); await sleep(150);
    check("wake above the charging voltage is warned about", /Wake is above your charging voltage/.test(p.text()));
    p.btn(/Back to the recommendation/).click(); await sleep(400);
    check("back to the recommendation restores 13.1 / 13.3", (p.$("#qs-pwr-sleep-val") || {}).textContent === "13.1 V" && (p.$("#qs-pwr-wake-val") || {}).textContent === "13.3 V" && !/Wake is above/.test(p.text()));
    p.$("#qs-pwr-continue").click(); await sleep(600);
    check("reading-the-car step", /How WiCAN reads the car/.test(p.h2()), p.h2());
    check("the pause rule quotes the measured pair", /sleep voltage \(13\.1 V, measured on your car: engine off\)/.test(p.text()) && /wake-up voltage \(13\.3 V\)/.test(p.text()), (p.text().match(/sleep voltage \([^)]*\)[^.]*\./) || [])[0]);
    check("defaults: every 5 s, pause with Power Saving, trouble codes off", p.$("#qs-rate-5").checked && p.$("#qs-pause-sleep").checked && !p.$("#qs-dtc").checked);
    check("the sleep voltage from the device is quoted", /13\.1 V|\d+\.\d V/.test(p.text()));
    check("vehicle-specific switch enabled because a profile was chosen", p.$("#qs-specific") && !p.$("#qs-specific").disabled && p.$("#qs-specific").checked);
    check("the Standard PIDs switch reads the choice; no Custom PIDs switch (Ali, 2026-10-07)", p.$("#qs-std") && p.$("#qs-std").checked && !p.$("#qs-std").disabled && /The 4 of the 8 the scan found that you chose/.test(p.text()) && !p.$("#qs-custom") && !/Custom PIDs/.test(p.text()), p.text().match(/The \d of the \d[^.]*/) && p.text().match(/The \d of the \d[^.]*/)[0]);
    p.$("#qs-pause-never").click(); p.fire(p.$("#qs-pause-never"), "change"); await sleep(150);
    check("Never pause shows the battery warning", /keeps the car's modules awake/.test(p.text()));
    p.$("#qs-rate-10").click(); p.fire(p.$("#qs-rate-10"), "change"); await sleep(150);
    p.tick(p.$("#qs-dtc")); await sleep(150);
    check("trouble codes on reveals the interval", !!p.$("#qs-dtcmin") && p.$("#qs-dtcmin").value === "60");
    p.setText(p.$("#qs-dtcmin"), "120");
    p.setText(p.$("#qs-minevent"), "2");
    /* the device's own file carries a parameter name twice (a car answering both oxygen-sensor
       PID sets under the old table, 2026-10-06): Finish must not send it as it is. Custom rows
       since 2026-10-07: a standard row that was not chosen leaves the config at Finish */
    p.M().autopidCfg.pids.push(
      { name: "OxySensor1_Volt", type: "custom", cmd: "0114", group: "default", parameters: [{ name: "OxySensor1_Volt", expression: "B2*0.005" }, { name: "OxySensor1_STFT", expression: "B3" }] },
      { name: "OxySensor1_FAER", type: "custom", cmd: "0124", group: "default", parameters: [{ name: "OxySensor1_FAER", expression: "[B2:B3]" }, { name: "OxySensor1_Volt", expression: "[B4:B5]" }] });
    /* a standard row the device stored that was NOT chosen (the firmware stores every row the
       scan found): Finish drops it */
    p.M().autopidCfg.pids.push({ name: "Throttle", type: "std", cmd: "01111", group: "default", parameters: [{ name: "Throttle", expression: "B3*100/255", unit: "%" }] });
    const custom0 = p.S().autopid.values.custom_enabled;
    p.btn(/Finish and restart/).click(); await sleep(1000);
    {
      const names = p.M().autopidCfg.pids.flatMap((x) => (x.parameters || []).map((q) => q.name));
      check("finish: no parameter name twice in the config PUT (the later one got _2)", new Set(names).size === names.length && names.includes("OxySensor1_Volt") && names.includes("OxySensor1_Volt_2"), names.filter((n) => /OxySensor1/.test(n)));
    }
    const puts = p.M().vehiclePuts || [];
    check("finish: PUT the car's entry with the name, the profile and its init", puts.length === 1 && puts[0].key === "1WCAN0FW0P0000001" && puts[0].body.name === "Bench car" && typeof puts[0].body.profile === "string" && puts[0].body.profile.length > 0 && "specific_init" in puts[0].body, puts[0] && puts[0].body);
    check("finish: the store cleared pending_profile and holds the profile", !(p.M().vehicles.vehicles[0] || {}).pending_profile && !!(p.M().vehicles.vehicles[0] || {}).profile);
    check("finish: the config PUT carries the profile's vehicle-specific rows", p.M().autopidCfg.pids.filter((x) => x.type === "specific").length > pids0, p.M().autopidCfg.pids.filter((x) => x.type === "specific").length);
    const ap = p.S().autopid.values;
    check("finish: autopid PUT enables polling, protocol follows the store, profile named", ap.enabled === true && ap.std_enabled === true && ap.std_protocol === "0" && ap.specific_enabled === true && ap.vehicle.length > 0, { enabled: ap.enabled, proto: ap.std_protocol, vehicle: ap.vehicle });
    check("finish: the reading rules landed in the autopid PUT; custom_enabled left as the device had it", ap.pause_below_mv === 0 && ap.pause_follow_sleep === false && ap.pause_mode === "requests_only" && ap.dtc_enabled === true && ap.dtc_scan_period_min === 120 && ap.min_event_interval_ms === 2000 && ap.custom_enabled === custom0, { pause_below_mv: ap.pause_below_mv, follow: ap.pause_follow_sleep, mode: ap.pause_mode, dtc: ap.dtc_enabled, dtc_min: ap.dtc_scan_period_min, ev: ap.min_event_interval_ms, custom: [ap.custom_enabled, custom0] });
    const smv = p.S().sleep_manager.values;
    check("finish: the measured pair is staged for Power Saving, switched on", smv.enabled === true && smv.sleep_mv === 13100 && smv.wake_mv === 13300, { enabled: smv.enabled, sleep_mv: smv.sleep_mv, wake_mv: smv.wake_mv });
    const cfgNow = p.M().autopidCfg;
    const byName = (n) => cfgNow.pids.find((x) => x.name === n) || {};
    /* since 2026-10-09 the mock stores a new car's rows at the detection like the firmware
       (the device's RPM / Speed / Coolant rows of before are the scan's rows now): the
       standard rows inherit the group's rate, the custom row with its own rate keeps it */
    check("finish: the default group runs at the chosen rate; the standard rows inherit it, a row with its own rate keeps it", cfgNow.groups[0].period_ms === 10000 && byName("OilTemp").period_ms === 2000 && cfgNow.pids.filter((x) => x.type === "std").every((x) => !x.period_ms), { period: cfgNow.groups[0].period_ms, own: cfgNow.pids.filter((x) => x.period_ms).map((x) => x.name + ":" + x.period_ms) });
    {
      /* the chosen four are all asked for and no standard row that was not chosen stays
         (the device stored eight at the detection, the probe's Throttle makes a ninth);
         the picked profile asks for 012F itself: that row stays beside the chosen standard
         one, as on the device (the wizard never drops a row the user ticked) */
      const cmds = cfgNow.pids.map((x) => String(x.cmd).toUpperCase());
      const std = cfgNow.pids.filter((x) => x.type === "std").map((x) => x.cmd).sort();
      check("finish: every chosen request is asked for, exactly the four chosen standard rows stay, Throttle (stored, not chosen) dropped", ["010C1", "010D1", "01051", "012F1"].every((c) => cmds.includes(c)) && std.join(",") === "01051,010C1,010D1,012F1" && !byName("Throttle").cmd && cfgNow.pids.filter((x) => x.type === "std").every((x) => x.enabled !== false), { std, other: cfgNow.pids.filter((x) => x.type !== "std").map((x) => x.cmd) });
    }
    check("finish: the custom rows (the dedupe fixture, the device's own) stayed", cfgNow.pids.filter((x) => x.type === "custom" && /^OxySensor1_(Volt|FAER)$/.test(x.name)).length === 2 && cfgNow.pids.some((x) => x.type === "custom" && x.name === "OilTemp"), cfgNow.pids.filter((x) => x.type === "custom").map((x) => x.name));
    check("done screen", /WiCAN is set up/.test(p.h2()), p.h2());
    check("done screen shows the VIN, the address and the router's name for WiCAN (no mDNS name)", /1WCAN0FW0P0000001/.test(p.text()) && /http:\/\/10\.42\.0\.62/.test(p.text()) && /shown as wican_[0-9a-f]+ in your router's device list/i.test(p.text()) && !/\.local/.test(p.text()));
    check("done screen: one USB connector row with the dongle's state", p.$$(".qs-kv dt").some((t) => /USB connector/.test(t.textContent)) && /ESPNetLink (paired|connected)/.test(p.text()) && /In use/.test(p.text()));
    check("done screen summarises the reading rules", /every 10 s, never pauses, trouble codes every 120 min/.test(p.text()), p.text().match(/every [^.]*min/) && p.text().match(/every [^.]*min/)[0]);
    check("done screen lists the measured pair", /sleeps after 5 min below 13\.1 V, wakes above 13\.3 V/.test(p.text()) && /Measured on your car/.test(p.text()) && !/Power saving is off/.test(p.text()), (p.text().match(/sleeps after[^M]*/) || [])[0]);
    check("no JS errors on the fresh-device run", p.errs.length === 0, p.errs.slice(0, 3));
  }

  /* ---------------- configured device ---------------- */
  {
    const p = boot("http://wican.local/", { apDefaultPassword: false });
    await sleep(1300);
    check("configured device: boots on Status, not the wizard", /^#\/?$|^$/.test(p.w.location.hash) && /Status/.test((p.$("#view h1") || {}).textContent || ""), p.w.location.hash);
    check("no focused layout on normal pages", !p.$("#app").classList.contains("setup-focus"));
    const navBtn = p.$$("#menu .nav-btn").find((b) => /Quick Setup/.test(b.textContent));
    check("sidebar: Quick Setup is the first DEVICE entry", navBtn && p.$$("#menu .nav-btn")[0] === navBtn);
    navBtn.click(); await sleep(600);
    check("the wizard opens on demand and the sidebar hides", /Quick Setup/.test((p.$("#view h1") || {}).textContent || "") && p.$("#app").classList.contains("setup-focus"));
    check("re-run: the safety screen offers Exit, not Skip", !!p.btn(/^Exit setup$/) && !p.btn(/Skip setup/));
    p.$$(".qs-agree input[type=checkbox]").forEach((c) => p.tick(c));
    p.btn(/^Continue$/).click(); await sleep(300);
    check("re-run: use case screen", /How will you use WiCAN/.test(p.h2()), p.h2());
    const wifiOnly = p.$('.qs-tile[data-use="wifi"]');
    check("WiFi-only choice is offered as a tile", !!wifiOnly);
    if (wifiOnly) wifiOnly.click();
    await sleep(300);
    p.btn(/^Continue$/).click(); await sleep(300);
    check("WiFi-only skips the details screen, which is not on the rail", /Secure the access point/.test(p.h2()) && !p.$('.qs-step[data-step="details"]'), p.h2());
    check("a device with its own AP password may keep it (Continue enabled with blank fields)", !p.btn(/^Continue$/).disabled && /already has your own password/.test(p.text()));
    /* 2026-12-18: a password that is kept needs no writing down */
    const keepNote = () => p.$$(".qs-body *").filter((e) => /Write it down now/.test(e.textContent)).some((e) => e.style.display === "none") ? "hidden" : /Write it down now/.test(p.text()) ? "shown" : "none";
    check("the kept password: no word about a new one to write down, the banner is two sentences", keepNote() !== "shown" && /uses your own password\. Nothing to do here/.test(p.text()), keepNote());
    p.setText(p.$("#qs-ap-pw"), "another-door-2026");
    check("a new password typed: the note says to write it down", keepNote() === "shown", keepNote());
    p.setText(p.$("#qs-ap-pw"), "");
    p.btn(/^Continue$/).click(); await sleep(700);
    check("re-run WiFi step: the stored network with a blank password needs no test (Continue)", /Join your home WiFi/.test(p.h2()) && !!p.btn(/^Continue$/) && !p.btn(/Test and continue/), [p.h2(), (p.$(".qs-foot button.pri") || {}).textContent]);
    check("re-run on a device running Access point + Station with a network: that stays the default, the auto-off box ticked", p.$("#qs-mode-apsta") && p.$("#qs-mode-apsta").checked && !!p.$("#qs-ap-auto") && p.$("#qs-ap-auto").checked, [(p.$("#qs-mode-apsta") || {}).checked, (p.$("#qs-ap-auto") || {}).checked]);
    p.setText(p.$("#qs-wifi-pw"), "another-password");
    check("a typed password brings the test back", !!p.btn(/Test and continue/), (p.$(".qs-foot button.pri") || {}).textContent);
    p.btn(/^Exit setup$/) ? null : null;
    p.nav("#/system"); await sleep(700);
    check("System > Maintenance has Run Quick Setup again", !!p.btn(/Run Quick Setup again/));
    check("sidebar is back on a normal page", !p.$("#app").classList.contains("setup-focus"));
    /* a fresh-looking device, but the user skipped: stays on Status */
    p.M().apDefaultPassword = true; await p.w.ping();
    p.w.sessionStorage.setItem("wican-setup-skip", "1");
    p.nav(""); await sleep(600);
    check("Skip setup for now: the default route stays on Status for this session", /Status/.test((p.$("#view h1") || {}).textContent || ""), (p.$("#view h1") || {}).textContent);
    check("the header still warns about the factory password", !p.$("#apwarn").hidden);
    p.w.sessionStorage.removeItem("wican-setup-skip");
    p.nav(""); await sleep(600);
    check("without the skip flag the default route opens the wizard again", /Quick Setup/.test((p.$("#view h1") || {}).textContent || ""));
    /* the resume link of a WiFi-only run carries the choice (the page state is lost at the new
       origin): the checks screen must not wait for Home Assistant */
    p.nav("#/setup/checks/wifi"); await sleep(700);
    check("a WiFi-only resume link: the checks screen with no Home Assistant card", /Connected through/.test(p.h2()) && p.$$(".qs-check").length >= 2 && !p.$$(".qs-check").some((c) => /Home Assistant/.test(c.textContent)), p.$$(".qs-check").map((c) => (c.querySelector("b") || {}).textContent));
    check("no JS errors on the configured-device run", p.errs.length === 0, p.errs.slice(0, 3));
  }

  /* ---------------- what the first screen says about the login (2026-12-18) ---------------- */
  for (const [name, auth, want, not] of [
    ["with an admin password", { required: true, mandatory: true, password: "correct horse 42", session: true }, /asks for the admin password, and so does Home Assistant/, /asks for no password|no login by default/],
    ["without one", undefined, /This page asks for no password/, /asks for the admin password|no login by default/]]) {
    const p = boot("http://wican.local/#/setup", auth ? { apDefaultPassword: false, auth } : { apDefaultPassword: false });
    await sleep(1300);
    check("the safety screen " + name + " says what is true there", want.test(p.text()) && !not.test(p.text()), (p.text().match(/This page asks[^.]*\./) || [])[0]);
  }

  /* ---------------- the USB step, scene by scene (2026-10-07) ---------------- */
  /* each scene is what the four routes answer (mock_api.js usbScene); the step is entered by its
     hash on a configured device, as a re-run would */
  const usbScene = async (usb, hash = "#/setup/usb", preset = {}) => {
    const p = boot("http://wican.local/", { apDefaultPassword: false, usb, ...preset });
    await sleep(1300);
    p.nav(hash); await sleep(700);
    return p;
  };
  {
    const p = await usbScene("none");
    check("nothing plugged in: all three tiles dim, the card says so, Continue is free, no question asked", p.$$(".qs-tile.later").length === 3 && !p.$(".qs-tile.sel") && /Nothing on the USB connector/.test(p.text()) && !p.btn(/^Continue$/).disabled && !p.$("#qs-nl-usb") && !p.$("#qs-eth-wifi"), p.h2());
    check("no JS errors (none)", p.errs.length === 0, p.errs.slice(0, 2));
  }
  {
    const p = await usbScene("eth");
    check("USB Ethernet adapter with an address: the tile lit, driver and address on the card, WiFi first ticked", p.$('.qs-tile[data-usb="eth"]').classList.contains("sel") && /USB Ethernet connected/.test(p.text()) && /ASIX adapter has the address 10\.42\.2\.37/.test(p.text()) && p.$("#qs-eth-wifi").checked && !p.$("#qs-eth-first").checked && /Settings > USB/.test(p.text()), (p.text().match(/USB Ethernet connected[\s\S]{0,120}/) || [])[0]);
    p.$("#qs-eth-first").click(); p.fire(p.$("#qs-eth-first"), "change"); await sleep(100);
    p.btn(/^Continue$/).click(); await sleep(400);
    check("Review names the adapter, cable first and its address", /USB connector/.test(p.text()) && /USB Ethernet adapter/.test(p.text()) && /cable first/.test(p.text()) && /Address 10\.42\.2\.37/.test(p.text()), (p.text().match(/USB connector[\s\S]{0,160}/) || [])[0]);
  }
  {
    const p = await usbScene("eth_nolink");
    check("the adapter without a network cable: no link yet, the cable asked for", /USB Ethernet adapter found, no link yet/.test(p.text()) && /Plug the network cable in/.test(p.text()) && /No link/.test(p.text()));
  }
  {
    const p = await usbScene("gps_nofix", "#/setup/usb", { apDefaultPassword: true });
    check("a GPS receiver on a fresh device: identified and read at once, waiting for a fix, no question (issue #978)", p.$('.qs-tile[data-usb="gps"]').classList.contains("sel") && /GPS receiver found, waiting for a fix/.test(p.text()) && /u-blox 7/.test(p.text()) && /23 sentences so far/.test(p.text()) && /No fix yet/.test(p.text()) && !/after the restart/.test(p.text()) && !p.$("#qs-nl-usb") && !p.$("#qs-eth-wifi"));
    p.btn(/^Continue$/).click(); await sleep(400);
    check("Review: the receiver row says waiting for a fix, nothing to apply", /USB GPS receiver/.test(p.text()) && /Waiting for a fix/.test(p.text()) && !/Read after the restart/.test(p.text()), (p.text().match(/USB connector[\s\S]{0,120}/) || [])[0]);
  }
  {
    const p = await usbScene("gps_off");
    check("the receiver with the USB GPS receiver switch off: ignored, the place of the switch named", /USB GPS receiver found, switched off/.test(p.text()) && /USB > Settings/.test(p.text()) && /Switched off/.test(p.text()));
  }
  {
    const p = await usbScene("gps");
    check("the receiver with a fix: satellites and the parameter names", /GPS fix/.test(p.text()) && /9 satellites/.test(p.text()) && /gps_latitude/.test(p.text()) && /Fix/.test(p.text()));
    p.nav("#/setup/done"); await sleep(900);
    check("Done with the receiver: the USB connector row says GPS fix", p.$$(".qs-kv dt").some((t) => /USB connector/.test(t.textContent)) && /GPS fix/.test(p.text()));
  }
  {
    const p = await usbScene("unknown");
    check("something else: named, what WiCAN supports listed, no tile lit, Continue free", !p.$(".qs-tile.sel") && /does not support/.test(p.text()) && /SanDisk Ultra/.test(p.text()) && /ASIX, Realtek RTL8152, CDC/.test(p.text()) && !p.btn(/^Continue$/).disabled);
  }
  {
    const p = await usbScene("espnetlink_nosim", "#/setup/usb", { apDefaultPassword: true });
    check("no SIM in the dongle: the card warns, the SIM row says what to do, the rows that need one are left out, Continue free", /ESPNetLink found, no SIM in it/.test(p.text()) && /Not found/.test(p.text()) && /Insert a SIM, then plug the dongle in again/.test(p.text()) && !/Network/.test(p.$(".qs-nlrows").textContent) && !/Signal/.test(p.$(".qs-nlrows").textContent) && /No SIM/.test(p.text()) && !p.btn(/^Continue$/).disabled, (p.$(".qs-nlrows") || {}).textContent);
    check("no SIM: the mode choice is still asked, USB Ethernet ticked on a fresh pairing", p.$("#qs-nl-usb") && p.$("#qs-nl-usb").checked);
  }
  {
    const p = await usbScene("espnetlink");
    check("a dongle paired over the cable and in use: the rows read live, USB Ethernet stays ticked (paired keeps its mode)", /ESPNetLink (paired|connected)/.test(p.text()) && /In use/.test(p.text()) && /over the cable/.test(p.text()) && /-59 dBm, good/.test(p.text()) && /10\.86\.12\.44/.test(p.text()) && /9 satellites/.test(p.text()) && p.$("#qs-nl-usb").checked);
    p.btn(/^Continue$/).click(); await sleep(400);
    check("Review for a paired dongle with nothing to change: a done row", p.$$(".qs-rv li").some((li) => /USB connector/.test(li.textContent) && /Paired|Connected over the cable/.test(li.textContent) && !li.querySelector(".ci.pend")));
  }
  {
    const p = await usbScene("espnetlink_home");
    check("a dongle paired as WiFi modem, WiCAN on the home WiFi: standing by, WiFi modem stays ticked", /ESPNetLink paired/.test(p.text()) && /Standing by/.test(p.text()) && /stands by/.test(p.text()) && p.$("#qs-nl-wifi").checked && !p.$("#qs-nl-usb").checked);
  }
  {
    const p = await usbScene("eth", "#/setup/checks");
    check("Checks with the adapter: the card from the device", p.$$(".qs-check").some((c) => /USB Ethernet connected/.test(c.textContent) && /10\.42\.2\.37/.test(c.textContent)));
    check("no JS errors (scenes)", p.errs.length === 0, p.errs.slice(0, 2));
  }

  console.log(fails ? ("\n" + fails + " check(s) FAILED") : "\nALL PASS");
  process.exit(fails ? 1 : 0);
})();
