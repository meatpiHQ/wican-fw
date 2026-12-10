/* The USB GPS receiver on the web UI (issue #978, 2026-10-11), over the mock:
   USB > Status gets a GPS receiver card while a receiver is on the connector
   (reading / fix / switched off), the connector card's last row reads "USB
   serial", the LTE & GPS card is the dongle's only, USB > Settings carries the
   USB GPS receiver switch (on by default) and the Dongle console tab the
   console switch only, and the Status page's System card gets a GPS row.
   Prints `USB GPS PROBE PASS`. Run after make_preview.py (plain and --min). */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import { JSDOM, VirtualConsole } from "jsdom";

const here = dirname(fileURLToPath(import.meta.url));
const html = readFileSync(join(here, "preview.html"), "utf-8");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let fails = 0;
const check = (n, ok, extra) => { console.log((ok ? "PASS " : "FAIL ") + n + (extra ? "  (" + String(extra).slice(0, 200) + ")" : "")); if (!ok) fails++; };

function boot(hash, preset) {
  const errs = [];
  const vc = new VirtualConsole();
  vc.on("jsdomError", (e) => errs.push(e.message));
  const dom = new JSDOM(html, {
    runScripts: "dangerously", url: "http://wican.local/" + hash,
    pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) {
      w.__mockPreset = preset;
      w.matchMedia = () => ({ matches: false, addListener() {}, addEventListener() {} });
      w.scrollTo = () => {}; w.HTMLCanvasElement.prototype.getContext = () => null;
    },
  });
  const w = dom.window, d = () => w.document;
  return {
    w, errs,
    text: () => (d().querySelector("#view") || {}).textContent || "",
    $: (s) => d().querySelector(s), $$: (s) => [...d().querySelectorAll(s)],
    card: (t) => [...d().querySelectorAll("#view .section")].find((c) => new RegExp(t).test(((c.querySelector("h3") || {}).textContent || "").trim())),
    nav: (h) => { w.location.hash = h; },
    rows: (c) => { const o = {}; if (!c) return o; const dts = [...c.querySelectorAll(".kv dt")]; for (const dt of dts) o[dt.textContent.trim()] = (dt.nextElementSibling || {}).textContent || ""; return o; },
    shown: (el) => !!el && el.style.display !== "none",
  };
}

(async () => {
  { /* the receiver read, no fix yet */
    const p = boot("#/usb", { usb: "gps_nofix" });
    await sleep(1500);
    const card = p.card("^GPS receiver$");
    check("USB > Status: a GPS receiver card while the receiver is on the connector", p.shown(card));
    const r = p.rows(card);
    check("the card names the receiver with its ids", /u-blox/.test(r["Receiver"] || "") && /1546:01a7/.test(r["Receiver"] || ""), r["Receiver"]);
    check("the card counts the NMEA sentences read", /NMEA, 23 sentences/.test(r["Reading"] || ""), r["Reading"]);
    check("the card says No fix yet, and why", /No fix yet/.test(r["Fix"] || "") && /view of the sky/.test(card.textContent));
    const cr = p.rows(p.card("USB Connector"));
    check("the connector card's last row is USB serial, naming the receiver", cr["USB serial"] !== undefined && /GNSS receiver, NMEA \(23 sentences\)/.test(cr["USB serial"]) && cr["Dongle console"] === undefined, cr["USB serial"]);
    check("the LTE & GPS card stays the dongle's: hidden for a plain receiver", !p.shown(p.card("LTE & GPS")));
    check("no JS errors", p.errs.length === 0, p.errs.slice(0, 2));
    /* the settings tab: the GPS switch, on */
    p.nav("#/usb/settings"); await sleep(600);
    /* the card is "GPS" since 2026-12-02 (meatpi-components#20): the USB
       receiver's switch and the order of the GPS sources */
    const sc = p.card("^GPS$");
    check("USB > Settings: a GPS card with the USB receiver's switch, on by default", !!sc && !!sc.querySelector('.frow[data-key="gps"] input[type=checkbox]') && sc.querySelector('.frow[data-key="gps"] input[type=checkbox]').checked, sc && sc.textContent.slice(0, 120));
    check("the switch's help names the default and the off meaning", /On by default/.test(sc.textContent) && /ignored/.test(sc.textContent));
    /* the console tab: the console switch only, with the new name */
    p.nav("#/usb/console"); await sleep(600);
    const cc = p.card("ESPNetLink Console");
    check("Dongle console tab: the console switch, named for the dongle, and no GPS row", !!cc && !!cc.querySelector('.frow[data-key="console"]') && /ESPNetLink console over USB/.test(cc.textContent) && !cc.querySelector('.frow[data-key="gps"]') && !/Dongle console$/.test(cc.textContent));
    /* a tick on the GPS switch stages ONE document with both keys */
    p.nav("#/usb/settings"); await sleep(400);
    const sw = p.$('#usb-gps-settings-card .frow[data-key="gps"] input[type=checkbox]');
    if (sw) { sw.checked = false; sw.dispatchEvent(new p.w.Event("change", { bubbles: true })); }
    await sleep(200);
    const staged = p.w.eval("store").pending.get("usb_acm_cli");
    check("unticking stages the component's whole document: gps false, console kept", !!staged && staged.gps === false && staged.console === false, JSON.stringify(staged));
    check("the header's Submit lights", /Submit Changes \(1\)/.test((p.$("#submitbtn") || {}).textContent || ""), (p.$("#submitbtn") || {}).textContent);
  }
  { /* the order of the GPS sources (components pull request 20; 2026-12-11) */
    const p = boot("#/usb/settings", { usb: "gps_nofix" });
    await sleep(1500);
    const src = (b) => b.$$('#usb-gps-settings-card .frow[data-key="gps_sources"] .rowflex').map((r) => ({
      text: r.querySelector("span").textContent, on: r.querySelector("input[type=checkbox]").checked }));
    const stagedList = () => { const d = p.w.eval("store").pending.get("usb_acm_cli"); return d ? d.gps_sources : null; };
    let r = src(p);
    check("the GPS card lists the three sources in the default order, ticked and numbered",
      r.length === 3 && /^1\. USB connector/.test(r[0].text) && /^2\. ESPNetLink over the network/.test(r[1].text) && /^3\. The car's own GPS/.test(r[2].text) && r.every((x) => x.on),
      JSON.stringify(r.map((x) => x.text.slice(0, 24))));
    check("nothing is staged before a change", stagedList() === null);
    p.$$('#usb-gps-settings-card .frow[data-key="gps_sources"] .rowflex')[2].querySelector('button[title="Higher priority"]').click();
    await sleep(150);
    r = src(p);
    check("Higher priority on the car: second in the list, the list staged", r.length === 3 && /^2\. The car's own GPS/.test(r[1].text) && stagedList() === "usb,car,link", stagedList());
    const box = p.$$('#usb-gps-settings-card .frow[data-key="gps_sources"] .rowflex')[0].querySelector("input[type=checkbox]");
    box.checked = false; box.dispatchEvent(new p.w.Event("change", { bubbles: true }));
    await sleep(150);
    r = src(p);
    check("a source unticked: out of the staged list, its row without a number, the others renumbered",
      stagedList() === "car,link" && r.length === 3 && !r[0].on && !/^\d+\. /.test(r[0].text) && /^1\. The car's own GPS/.test(r[1].text), stagedList() + " " + JSON.stringify(r.map((x) => x.text.slice(0, 24))));
    check("one document staged: Submit Changes (1)", /Submit Changes \(1\)/.test((p.$("#submitbtn") || {}).textContent || ""));
    check("no JS errors", p.errs.length === 0, p.errs.slice(0, 2));
    /* a list the unit holds in another order, with a source left out */
    const q = boot("#/usb/settings", { usb: "none", gpsSources: "car,usb" });
    await sleep(1500);
    const qr = src(q);
    check("the unit's own order is shown: the car, the USB connector, and the ESPNetLink unticked last",
      qr.length === 3 && /^1\. The car's own GPS/.test(qr[0].text) && /^2\. USB connector/.test(qr[1].text) && !qr[2].on && /^ESPNetLink over the network/.test(qr[2].text), JSON.stringify(qr.map((x) => x.text.slice(0, 24))));
  }
  { /* the car's own fix is the one served (car_gps, 2026-12-11): the page names its source */
    const p = boot("#/status", { usb: "car" });
    await sleep(1500);
    const g = p.rows(p.card("^System$"))["GPS"] || "";
    check("Status > System: the GPS row names the car, with the accuracy and without a satellite count", /Car's own GPS/.test(g) && /±6 m/.test(g) && !/satellites/.test(g) && !/ESPNetLink|USB receiver/.test(g), g);
    /* a receiver on the connector while the car's fix is served */
    const q = boot("#/usb", { usb: "gps_car" });
    await sleep(1500);
    const card = q.card("^GPS receiver$");
    const r = q.rows(card);
    check("USB > Status, a receiver read while the car's fix is served: the card does not show the car's place as the receiver's",
      q.shown(card) && r["Location"] === undefined && r["Satellites"] === undefined && /Car's own GPS/.test(card.textContent) && !!card.querySelector('a[href="#/usb/settings"]'), JSON.stringify(r));
    const s = boot("#/status", { usb: "gps_car" });
    await sleep(1500);
    const sg = s.rows(s.card("^System$"))["GPS"] || "";
    check("Status > System with both: the row names the car, not the receiver", /Car's own GPS/.test(sg) && !/USB receiver/.test(sg), sg);
    check("no JS errors", p.errs.length === 0 && q.errs.length === 0 && s.errs.length === 0, [...p.errs, ...q.errs, ...s.errs].slice(0, 2));
  }
  { /* the fix */
    const p = boot("#/usb", { usb: "gps" });
    await sleep(1500);
    const r = p.rows(p.card("^GPS receiver$"));
    check("with a fix: the Fix chip, satellites, location, speed, heading, altitude, accuracy, age", /Fix/.test(r["Fix"] || "") && r["Satellites"] === "9" && /-25\.344400, 131\.036900/.test(r["Location"] || "") && /1\.1 km\/h/.test(r["Speed"] || "") && /271°/.test(r["Heading"] || "") && /89 m/.test(r["Altitude"] || "") && /±4 m/.test(r["Accuracy"] || "") && /0\.8 s/.test(r["Age"] || ""), JSON.stringify(r));
    check("the note says where the fix goes", /gps_latitude/.test(p.card("^GPS receiver$").textContent) && /Home Assistant/.test(p.card("^GPS receiver$").textContent));
  }
  { /* the switch off: ignored */
    const p = boot("#/usb", { usb: "gps_off" });
    await sleep(1500);
    const card = p.card("^GPS receiver$");
    const r = p.rows(card);
    check("switched off: the card stays, Reading reads Off, the note points at USB > Settings", p.shown(card) && /Off/.test(r["Reading"] || "") && r["Fix"] === undefined && /switched off under/.test(card.textContent) && !!card.querySelector('a[href="#/usb/settings"]'), JSON.stringify(r));
    const cr = p.rows(p.card("USB Connector"));
    check("the connector row says ignored", /GNSS receiver, ignored \(USB GPS receiver is off\)/.test(cr["USB serial"] || ""), cr["USB serial"]);
  }
  { /* nothing on the connector */
    const p = boot("#/usb", { usb: "none" });
    await sleep(1500);
    check("nothing on the connector: no GPS card, the row reads not bound", !p.shown(p.card("^GPS receiver$")) && /not bound/.test(p.rows(p.card("USB Connector"))["USB serial"] || ""));
  }
  { /* the dongle over USB: the page as before */
    const p = boot("#/usb", { usb: "espnetlink" });
    await sleep(1500);
    check("the dongle on the cable: no GPS card, the LTE & GPS card shown", !p.shown(p.card("^GPS receiver$")) && p.shown(p.card("LTE & GPS")));
  }
  { /* the Status page's row */
    const p = boot("#/status", { usb: "gps" });
    await sleep(1500);
    const r = p.rows(p.card("^System$"));
    check("Status > System: a GPS row with the satellites, the accuracy and the source", /9 satellites/.test(r["GPS"] || "") && /±4 m/.test(r["GPS"] || "") && /USB receiver/.test(r["GPS"] || ""), r["GPS"]);
    const q = boot("#/status", { usb: "gps_nofix" });
    await sleep(1500);
    check("Status > System: Receiver found, no fix yet while it waits", /Receiver found, no fix yet/.test(q.rows(q.card("^System$"))["GPS"] || ""), q.rows(q.card("^System$"))["GPS"]);
    const n = boot("#/status", { usb: "gps_off" });
    await sleep(1500);
    check("Status > System: no GPS row with the switch off", n.rows(n.card("^System$"))["GPS"] === undefined);
    const z = boot("#/status", { usb: "none" });
    await sleep(1500);
    check("Status > System: no GPS row with nothing on the connector", z.rows(z.card("^System$"))["GPS"] === undefined);
  }
  console.log(fails ? `USB GPS PROBE FAIL (${fails})` : "USB GPS PROBE PASS");
  process.exit(fails ? 1 : 0);
})();
